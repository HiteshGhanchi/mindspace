# Student Mindmap · Scaling step by step

Dec 20, 2026 · @Hitesh

## Assumptions and baseline

Every step scales by splitting work per student or per file, and every step writes to one shared Postgres. The only hard ceilings are Bedrock quotas, the Postgres write path, and students’ own network. Numbers below are for one test of **5,000 students**, with **100,000** shown for growth.

| Assumption | Value |
| --- | --- |
| Test | 50 questions, 180 min, 3 sections |
| Telemetry | \~300 events per student; a chunk file every 5 min + one at submit (\~37 files, \~6 KB each) |
| Photos | \~20 questions with photos, \~24 photos per student, \~150 KB each after resizing on the phone |
| Triage | \~10 questions per student sent to the AI |
| Compute | an existing Kubernetes cluster (assumption given); Argo Workflows orchestrates; KEDA scales queue workers |
| Managed pieces | S3 (files), SQS (queues), Postgres (system of record), Redis (cache + rate limiter), Bedrock (models) |

**Two kinds of workers:**

- **Queue worker:** a pod that stays running, takes one message at a time from an SQS queue, and is scaled by KEDA on queue length. Used where work arrives unpredictably: chunks, photos, one-by-one prompts.
- **Job worker:** a Kubernetes Indexed Job started by Argo for one test. Each pod gets a bundle number (100 students per bundle), processes it with one bulk read and one bulk write, and exits. `parallelism` is the concurrency cap. Used where all the work is known up front.

## 1. Telemetry ingestion (during the exam)

Telemetry scales because the phone writes straight to S3 and our side only issues links and inserts small batches. The only burst is the submit minute, and the chunk queue absorbs it.

**Flow:**

1. Each event goes into the phone’s local log first.
2. Every 5 min, and once at submit, the phone asks the **upload-link API** for a pre-signed link and uploads a gzip chunk straight to S3.
3. S3 sends an ObjectCreated notice to the **SQS chunk queue**.
4. **Event writer** pods (queue workers) download the chunk, validate it, and insert `telemetry_chunk` + `attempt_event` rows in one transaction. The insert is idempotent on (attempt, chunk\_no) and event\_id.
5. After 5 failures, the message goes to a dead-letter queue.

| Measure | 5,000 students | 100,000 students |
| --- | --- | --- |
| Chunk files per test | \~185,000 (\~1 GB) | \~3.7M (\~22 GB) |
| Average upload rate over 3 h | \~17 files/s | \~340 files/s |
| Submit-minute burst | \~80 files/s | \~1,700 files/s |
| Upload-link API calls | same as files; stateless pods behind a load balancer, scaled on CPU | same |
| Event rows inserted | \~1.5M (\~140/s average) | \~30M (\~2,800/s average) |
| Event writer pods (KEDA) | 2–4 | 20–40, capped so Postgres sees a steady stream |

**What protects each part:**

- **S3:** keys are spread by attempt (`t7/gt3/att_8812/…`), so no single prefix gets hot. S3 handles thousands of writes per second per prefix.
- **Queue:** the submit burst simply waits in SQS. With the writer cap, a 1,700/s spike drains in a few minutes; nobody is waiting live for those inserts.
- **Phone:** if the network drops, the local log keeps everything and the uploader retries. Nothing is lost; it arrives late.
- **Postgres:** each chunk is one small transaction of \~70 rows. The pod cap, not the student count, decides the write rate.

## 2. Photo upload (after the exam, 2-hour window)

Photo upload uses the same pattern as telemetry: straight to S3, a notice into SQS, a small queue worker per photo. The real limit is the students’ network, and the 2-hour window plus background retries cover it.

**Flow:**

1. The app makes **one call per student** to the upload-link API. The API checks ownership, the open window and the 4-per-question cap, then returns pre-signed POST links (exact key, JPEG only, 2 MB cap, 15-min expiry).
2. On the phone, each photo is turned upright, resized to 1008×1344 (\~150 KB) and checked for blur or blank. It then uploads in the background.
3. S3 sends an ObjectCreated notice to the **SQS photo queue**.
4. **Photo intake** pods (queue workers) check size and type, compute a perceptual hash and run a quality check. They write one `rough_work_ref` row per photo.

| Measure | 5,000 students | 100,000 students |
| --- | --- | --- |
| Photos | \~120,000 (\~18 GB) | \~2.4M (\~360 GB) |
| Upload rate, first hour | \~30–100/s | \~600–2,000/s |
| Link API calls | 5,000 | 100,000 |
| Photo intake pods (KEDA) | 2–4 | 20–40 |
| `rough_work_ref` rows | \~120,000 | \~2.4M |

**What protects each part:**

- **S3** absorbs the upload burst directly; keys are spread by attempt and question.
- **Students’ network** (e.g. one campus Wi-Fi): photos are shrunk to \~150 KB before upload; uploads retry in the background; the 2-hour window lets students finish later or over mobile data.
- **Postgres:** one small row per photo, at a rate set by the intake pod cap.

## 3. S1 facts, S2 class stats, S3 triage

These three steps are a burst we start ourselves when the upload window closes, so we pace them with a concurrency cap. Argo runs them in order and waits for each to finish (barriers), because S3 needs the class medians from S2.

**How a job worker step runs:**

1. Argo cuts the sorted attempt list into bundles of 100.
2. Argo starts an Indexed Job with `completions` = number of bundles and `parallelism` = 50.
3. Each pod’s index is its bundle: one bulk read, the work in memory, one bulk upsert, then exit.
4. A crashed index is retried alone. Upserts on (attempt, question) make retries safe.

| Step | Kind | Per bundle | 5,000 students | 100,000 students | 1M students |
| --- | --- | --- | --- | --- | --- |
| S1 facts + correctness (answer key) | job, bundles of 100 | read chunk files from S3, write 5,000 `question_fact` rows | 50 bundles, \~5 s | 1,000 bundles, \~1 min | 10,000 bundles, \~8–10 min |
| S2 class stats (barrier) | job, 1 pod | one SQL pass: % correct, median time of correct solvers per question | seconds over 250k rows | seconds over 5M rows | partition by test, or run on Athena over Parquet |
| S3 triage + labels | job, bundles of 100 | read facts + cached class stats, write `triage_item` rows + one outbox message per triaged question (Case B) | \~5 s, \~50k triaged | \~1 min, \~1M triaged | \~10 min |

**What protects each part:**

- **Pods:** work is per student with no shared state, so it splits perfectly. A bigger test just means more bundles.
- **Postgres:** bulk inserts at \~100k+ rows/s. `parallelism` is raised only as far as Postgres absorbs. Reads for S1 come from S3, not Postgres.
- **Cluster size:** on a fixed cluster, keep `parallelism` and accept a longer run; with an autoscaler (Karpenter or Cluster Autoscaler), raise it for the burst.

## 4. S4 AI ruling: batch vs one by one

S4 is the only step where speed is set by someone else’s limit: Bedrock’s batch job limits (Case A) or our tokens-per-minute quota (Case B). Pods never decide the speed here. Each prompt is \~4.7k input tokens (2 photos + text) and \~400 output.

### Case A · Batch (half price, plan for up to 24 h)

1. A **batch dispatcher** (job, 1 pod) reads the test’s triage rows and writes JSONL files to S3. Each line is one prompt with the photos inside as base64, \~250 KB a line, \~4,000 lines per 1 GB file.
2. It starts one Bedrock batch job per \~20k prompts (5 GB per job) with one API call each.
3. Argo waits on the job-completion event. Waiting costs nothing.
4. **Result reader** pods (job, bundles of output files) parse the outputs by recordId and upsert `question_ruling` rows. Low-confidence or failed lines are re-run on Sonnet 5.5 as normal calls.

| Measure | 5,000 students | 100,000 students |
| --- | --- | --- |
| Prompts | \~50,000 (\~12.5 GB of files) | \~1M (\~250 GB) |
| Jobs (\~20k prompts each) | 3 | 50 |
| Jobs running at once (quota: 10) | all 3 | 5 waves of 10 |
| Time | up to 24 h (often much less) | up to 24 h per wave unless the concurrent-job quota is raised |
| Cost | \~$17 | \~$340 |

### Case B · One by one (full price, time = tokens ÷ quota)

1. S3 triage writes one message per triaged question (IDs only) to the **SQS prompt queue** through the outbox.
2. **AI worker** pods (queue workers, scaled by KEDA) take a message, which is hidden from other pods for 2 min. They load the question, approaches, labels and photos, then build the prompt.
3. Each pod asks the **Redis rate limiter** for tokens, calls Bedrock once and upserts `question_ruling`. Then it deletes the message.
4. Throttled (429) or crashed → the message reappears and is retried. After 5 failures it goes to the dead-letter queue. Results appear for students one at a time.

| Tokens-per-minute quota | 5,000 students (\~235M tokens) | 100,000 students (\~4.7B tokens) | Calls in flight needed |
| --- | --- | --- | --- |
| 1M | \~4 h | \~3.3 days | \~15 |
| 4M | \~1 h | \~20 h | \~55 (e.g. 10 pods × 6) |
| 10M | \~25 min | \~8 h | \~140 |

Quota values are examples; the real ones are in AWS Service Quotas and can be raised on request. Cost: \~$34 for 5k students, \~$670 for 100k.

### Choosing

- **Default: Case A.** Cheapest, and next-day feedback is fine for mocks and homework.
- **Case B** when an institution wants same-day feedback, or the test is small.
- **Hybrid deadline:** submit as batch, and stop jobs still running after e.g. 2 h. Completed rulings are kept, and only the remaining prompts run as Case B. That guarantees a finish time at a slightly higher cost.
- **At 100k+ students,** Case B needs a raised quota, so Case A (with a raised concurrent-job quota) is the realistic default.

## 5. S5, S6, Layer 2 and Layer 3

After the rulings, everything is cheap code plus one small text AI call per student. These steps take minutes even at 100k students.

| Step | Kind | What it does | 5,000 students | 100,000 students |
| --- | --- | --- | --- | --- |
| S5 approach timing (barrier) | job, 1 pod | median time per approach\_id per question, correct solvers only, ≥ 10 students | seconds | seconds–a minute |
| S6 question cards (Layer 1) | job, bundles of 100 | diagnosis table + guardrails on the ruling + minutes saveable; 50 cards per student | 250k rows, \~5 s | 5M rows, \~1 min |
| Layer 2 test summary | job, bundles of 100 | totals, per section, per concept, diagnosis counts, time sinks (threshold, min 5) | \~5 s | \~1 min |
| Layer 2 test insight (AI) | Case A: 1 batch job · Case B: insight queue + insight worker | 1 call per student, \~1.2k in / 400 out | A: up to 24 h, \~$0.80 · B: \~2 min at 4M TPM, \~$1.60 | A: 5 jobs, \~$16 · B: \~30 min at 4M TPM, \~$32 |
| Layer 3 profile update | job, bundles of 100 | blend concept, skill, section and trait rows; update repair status (times seen, met streak, recurring or resolved, action followed) | \~5 s | \~1 min |

**Points specific to these steps:**

- **Order per student:** Layer 3 applies a student’s tests in order, with one lock per student, so GT3 never lands before GT2. Students don’t depend on each other, so bundles still run in parallel.
- **Fixed size:** a profile stays \~2–4 KB per student however many tests they take. Storage grows with students, not with tests.
- **Grade corrections:** if the exam module later changes the key or grades, only S1, S2 and S6 (and the summaries after them) re-run. Rulings are reused, so there is no new photo AI cost.

## 6. Pre-exam strategy

The strategy step is light: code scores candidate plans in milliseconds, and the AI call is \~1.15k tokens of text. The only thing to plan for is many students opening the screen just before a test, which caching and the rate limiter handle.

**Flow:**

1. The exam module publishes the next test’s layout.
2. A **planner** job (bundles of 100) reads each student’s profile and last 5 summaries and writes 3 scored `candidate_plan` rows.
3. The **context builder** writes the \~1.15k-token prompt (trends, behaviour, active problems, weak concepts, candidates) and caches it in Redis.
4. The AI picks and adjusts one plan; code validates it and stores `strategy_plan`.
5. The app reads the stored plan from Redis or Postgres. It is never regenerated.

| Mode | How | 5,000 students | 100,000 students |
| --- | --- | --- | --- |
| Case A · batch (night before) | 1 job per \~20k students, plans ready before anyone opens the app | 1 job, \~$0.80, done overnight | 5 jobs, \~$16 |
| Case B · on open | strategy queue → strategy worker; per-key lock stops double taps | \~8M tokens; even if all open in 30 min (\~170/min), well inside a 4M TPM quota | \~160M tokens; 40 min at 4M TPM if all open at once, so pre-generating (Case A) is safer |

After the test, Layer 2 compares the plan with what happened (order followed? Maths within its box?). That sets “action followed” in the profile for the next plan.

## Limits summary

Four things set the ceiling; everything else scales by adding pods or bundles.

| Limit | Where it bites | What we do |
| --- | --- | --- |
| Bedrock quotas (tokens per minute; batch jobs at once) | S4 photo rulings, and Case B for insight and strategy at 100k+ | Triage halves the prompts; batch by default; ask AWS to raise quotas; hybrid deadline for fixed finish times |
| Batch finish time (no guarantee, plan for 24 h) | S4 Case A | Accept next-day feedback, or use Case B or the hybrid deadline |
| Postgres write path (one primary) | Event writer, S1, S3, S6 bulk upserts | Pod and parallelism caps; bulk COPY/upsert; partition big tables by test; S1 reads from S3; read replica for reads |
| Students’ network | Telemetry at submit, photo upload | Local log on the phone, background retries, 2-hour photo window, photos shrunk to \~150 KB |

**End-to-end for 5,000 students** (after the photo window closes):

- S1–S3: under a minute.
- S4: up to 24 h with batch, or \~1 h one by one at 4M TPM.
- S5, S6, Layer 2 summary and Layer 3: a few minutes.
- Layer 2 insight: up to 24 h with batch, or \~2 min one by one.
