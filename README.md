# Student Mindmap

A working prototype for Brillianse.ai: **multi-modal ingestion** (exam telemetry and rough-work photos), **memory that accumulates
across tests** (a fixed-size per-student profile), and **token-efficient prompting** (no raw logs, past rough work or transcripts
in any prompt). It ingests device events and photos through queues and idempotent writers, analyses every attempt with code plus
one AI call per triaged question, writes a verified post-test insight ("Q14: substitution instead of king's property, 8.5 min
saveable"), updates a structured profile that tracks which problems recur or get resolved, and plans the next test.
Three AI calls in total, all small, all validated by code. It runs in the cloud (S3, SQS, Lambda, Step Functions, Neon Postgres, Cloudflare Pages) and a web app shows every result, every prompt and the token ledger.

**This repo is a working slice of a larger design.** [The system we want to build](#the-system-we-want-to-build-the-design) summarises the three design documents in `docs/`; [What this demo covers](#what-this-demo-covers-of-that-design) says, area by area, what is built, simplified or not built.

## Try it live

**https://student-mindmap.pages.dev** (needs the demo access code from whoever shared this repo; reviewers never need an API key, every AI call happens server-side).

1. Enter the access code.
2. **Take a test as a new student** (5 minutes, 6 questions): watch the three-tab telemetry panel (on device, uploads to S3, what the server stored). Tick the coaching demo to see plan nudges.
3. Upload photos of your rough work (the sample `photos/real/q14_kings_property.jpg` fits Q3), then "Close upload window and analyse": each pipeline stage turns green with counts.
4. Read your feedback, then your plan for the next exam.
5. Or **explore an existing student** (Aarav, Diya, Kabir with Grand Tests 1 to 3 already analysed) and the **How it works** page (token ledger, the exact prompts, tokens-vs-tests chart).

**[demo.md](demo.md)** is the tester's guide: every telemetry event with how to trigger it, a 14-row checklist that covers each feature once, how to check the data in Neon, the live-AI check, and the plan-vs-actual loop.
Limits per visitor per day: 3 analysis runs. The live AI budget is $0.25 a day; once used, replies come from recorded fixtures and the page says so.

## Deployed stack

| Piece | Service | Notes |
|---|---|---|
| Web app (Vite, static) | Cloudflare Pages, project `student-mindmap` | `make web-deploy` (needs `npx -y wrangler@3 login`) |
| Public API | API Gateway HTTP API (throttled 10 req/s) + Lambda `mindmap-api` (FastAPI via Mangum) | upload links, exam start, read endpoints, analyse and progress |
| Files | S3: telemetry, photos, batch (private, SSE-S3, CORS for the web origin, 30-day expiry) | pre-signed PUT from the browser |
| Queues | SQS chunk and photo queues with dead-letter queues (5 receives) | S3 ObjectCreated notifications feed them |
| Queue workers | Lambdas `mindmap-event-writer` and `mindmap-photo-intake`, SQS triggers with a concurrency cap | idempotent; partial-batch failure reporting |
| Orchestration | Step Functions Standard `mindmap-pipeline` + Lambda `mindmap-stage` | Map states of 100 per bundle, barriers at S2 and S5 |
| Database | Neon Postgres (Singapore), pooled connection; Lambdas outside any VPC | Postgres tables replace Redis (cache lock, rate limit, seen-map) |
| AI | Claude Haiku 5.5, Sonnet 5.5 on retry, key in SSM; recorded fixtures as fallback | budget guard, per-visitor limits, token ledger |
| Secrets | SSM Parameter Store (SecureString): database URL, Anthropic key, demo code | read at cold start, never in the repo or the browser |
| Cost guard | AWS Budgets alert at $10 a month; Anthropic spend cap on the key | all services are inside free tiers at demo volume |

Region `ap-south-1`. Everything is created by the AWS CLI scripts in `infra/aws/`, with an account guard that refuses to run in the wrong account:
`make aws-up` (S3, SQS, SSM, budget), `make aws-m3` (Lambdas, triggers, notifications, API), `make aws-m5` (Step Functions; `SEED=1` also analyses the seeded tests),
`make web-deploy`. **`make destroy`** removes every AWS resource the project created (`make destroy DRY=1` lists them first); the Neon project and the Pages
project are removed from their own dashboards. Local and cloud run the same code: `ENV=local` uses Docker stand-ins, `ENV=cloud` uses the real services
(`.env` vs `.env.cloud`, and the database guard refuses a mix-up).

## Run it locally

Prerequisites: Docker with Compose, Python 3.11+. No API key needed (default `AI_MODE=recorded` replays stored responses).

```bash
make install   # .venv + dependencies
make up        # Postgres 16, Redis 7, MinIO, ElasticMQ + schema
make seed      # question bank, personas, 200-student class, telemetry, photos, recorded AI fixtures -> Postgres
make demo      # narrated end-to-end run (about 5 min the first time, seconds after), then serves the UI and opens it
make test      # pytest
```

`make demo NOUI=1` skips the server. `make ui` serves the read-only UI alone at http://127.0.0.1:8000.
The exam web app locally: `make api` and `make web` (`make web-install` once), see [demo.md](demo.md).
`AI_PROVIDER=claude AI_MODE=live make demo` makes real calls (needs `ANTHROPIC_API_KEY`). Live Claude runs inside the deployed pipeline for a reviewer's own attempt (ruling, insight, plan; checked on a real attempt, about 0.7 cents in total)
and in `scripts/ai_check.py`; `batch` mode has only been exercised against stubs.

Handy single steps: `make ingest-demo` · `make photos-demo` · `make analyze-show` · `make ai-show` · `make cards-show` ·
`make insight-show` · `make profile-show` · `make strategy-show` · `make tokens` · `make guards`.

## Where each requirement is shown

| Problem statement requirement | Where |
|---|---|
| **1. Ingest telemetry (time per question, navigation order, attempt status) and rough-work images; the AI analyses both** | `make ingest-demo` (chunks, offline gap, duplicate chunk) and `make photos-demo` (pre-signed links, pHash, blur/blank). Code: `mindmap/ingestion/`. Telemetry becomes facts in S1/S3 (`mindmap/analysis/`); the **photo plus those facts** go to AI call #1 (`ai/prompts/ruling.py`, `analysis/s4_ruling.py`). UI: Feedback page. |
| **2a. Granular post-exam feedback: conceptual mistakes, inefficient methods, time sinks** | S4-S6 question cards: `make cards-show` prints the att_8812 Q14 card. UI: `/attempt/att_8812` (section table, time sinks, mistakes by concept, insight, actions). |
| **2b. Insights accumulate so weak areas get repaired** | Layer 3 profile with repair fields (`times_seen`, `met_streak`, status new/open/improving/resolved/recurring, `action_followed`): `make profile-show`. UI: `/student/s_1042/profile`. Kabir's weak concepts go open, improving, resolved; Aarav's problems stay recurring and his actions are judged not followed. |
| **3. Adaptive pre-exam strategy (section order, time-boxing, question selection)** | `make strategy-show`: planner scores 72 plans, AI call #3 picks and adjusts within 10%, code validates. UI: `/student/s_1042/strategy/GT4` (plan, boxes, rules, why, exact prompt with token count). |
| **4. Token optimisation, no prompt dumping; state management, compression, structured profiles** | `make tokens` (ledger, budget, chart `docs/token_chart.png`), `make guards` (the five pytest guards), `docs/token-budget.md`. UI: `/system`. Naive prompts reach 188,709 tokens by test 10; Mindmap stays between 1,086 and 1,316. |
| **Deliverable: architecture + data/memory schema + working prototype** | `docs/architecture-mapping.md`, `docs/schema.md`, this repo. |

The narrated `make demo` follows one record, **att_8812 Q14**, through every step and prints each of the three prompts once.

## The system we want to build (the design)

Three design documents in `docs/` describe the full system. This section summarises them; the prototype is a working slice of it.

* [Student Mindmap · system design](<docs/Student Mindmap · system design.md>): problem, scope, architecture, data model, rules, costs, timeline.
* [Student Mindmap · AI blocks](<docs/Student Mindmap · AI blocks.md>): the three AI calls: prompt tables, samples, output schemas, checks, cost.
* [Student Mindmap · Scaling step by step](<docs/Student Mindmap · Scaling step by step.md>): how each step scales from 5,000 to 100,000 and 1M students.

### What it is for
Brillianse sells to institutions; the student is the user. Mindmap turns each student's exam telemetry and rough-work photos into a
small, structured memory, and an AI reads that memory to give **post-exam feedback** and a **pre-exam test-taking strategy**. "Weak areas"
means two things, both first-class in the student model: *conceptual* (concept tags) and *behavioural* (patterns such as pacing, order, answer changes, fatigue).
The scored constraint is token efficiency: no raw logs, rough work or history dumped into prompts.

### Principles
1. **Rules first, AI second.** Code computes every fact, class statistic, triage choice and number; the AI is used only for judgement,
   in exactly three places: one Claude Haiku 5.5 call per *triaged question*, one per *student per test*, one per *student before a test*.
2. **No prompt dumping.** Three memory layers (question card, test summary, fixed-size profile); prompts carry conclusions and 5-test
   trends, about 1k tokens whatever the history length.
3. **Local-first telemetry.** Events go to an on-device log and upload every 5 minutes straight to S3, so servers carry almost no exam-time traffic.
4. **Postgres is the record, SQS is the work.** Stateless workers pull jobs from queues and autoscale on queue depth; photo rulings run as batch inference.
5. **Generate once, serve forever.** Every AI output is stored by `(subject, type, input_hash, prompt_version)`; a student always sees the same answer, there is no regenerate button, and re-runs spend no tokens.
6. **Guardrails on every AI output.** Fixed schemas with IDs and enums we own, validated by code; one retry (Sonnet for rulings), then a code fallback.

### Assumptions
The exam/grading module ("the host") owns questions, keys, concept tags, a teacher's reference solution and the test layout; Mindmap is part of the same platform.
A chapter that appears in a test has been taught (coverage is not tracked). Expected time, difficulty and approach timings are *derived from the class*, not given.
During the exam only behaviour telemetry is collected (the host saves and grades answers). Photos are uploaded after the exam straight to our S3.
Telemetry feeds feedback, not marks, so anti-cheating is out of scope. Design load: 5,000 students per test normally, 100,000 as the stress case.

### The five phases
| Phase | What happens |
|---|---|
| 1. Question context (test published) | Sync questions, keys, tags, reference solutions and layout from the host (edits create a new version); transcribe a handwritten reference once with Sonnet 5.5 vision; at close, derive question stats and bundle the test context (~2 MB) into Redis so 5,000 workers cause one Postgres read, not 450,000. |
| 2. Ingestion (during and right after the test) | Device log -> 5-minute gzip chunks -> S3 (pre-signed link fetched once at exam start) -> chunk queue -> event writer. After close: an attempt closer checks sequence gaps (complete / partial / auto-closed), then an ingestion job joins events with the host's exam results; the official result wins. Photos: one link call per student, resized on the phone to 1008x1344 (~150 KB), photo queue, intake (pHash duplicates, OpenCV blur/blank, upright rotation). |
| 3. Analysis (after close) | S1 facts, S2 class stats (barrier), S3 triage, **S4 AI ruling**, S5 approach timing (barrier), S6 attempt card. |
| 4. Memory (once per test) | Cards -> test summary (code, ~600 tokens) -> **AI test insight** -> blend into the fixed-size student profile. |
| 5. Prompts (on schedule) | Post-exam insight ready when analysis ends; **AI pre-exam strategy** generated 24 hours before the next test. |

### Analysis rules (all plain code with fixed thresholds)
* **S1 facts:** visit time from `question_entered` to `question_left` on the monotonic clock, with time between `app_backgrounded` and `app_foregrounded` cut out; visits, first-answer time, answer path (each change labelled wrong->right, right->wrong, wrong->wrong), outcome (correct / wrong / skipped / not reached), position, review flag. Provisional correctness against the key right after close; the host's grade overrides it, and a key change re-runs only S1, S2 and S6, never the photo rulings.
* **S2 class stats** (timed tests with complete telemetry only): correct rate (correct / answered), median and quartiles of correct solvers' time, small classes blended with the concept median under 30 solvers, difficulty band (easy >= 70%, hard < 40%).
* **S3 triage:** speed ratio `r = time / median of correct solvers`; bands fast < 0.7, normal, slow 1.5-2.5, very slow > 2.5; decisiveness labels; a guess flag under 0.2x the median. Photos are read when a question is wrong, `r >= 1.5` or the answer changed (up to 15 per student), plus up to 25 fast correct solvers per question across the class so fast approaches are *discovered*.
* **S4 ruling (AI):** one Haiku 5.5 request per triaged question with all that question's photos (max 4), the question, the approach list with fixed IDs and the teacher's reference steps, and the rule labels. Output: approach_id (from the list), matches_specified, error type and step, 12 work-quality checks, confidence. Never raw events. Low confidence (< 0.7), invalid JSON or a failed check re-runs once on Sonnet 5.5.
* **S5 approach timing:** median time per approach among correct solvers, used only with at least 10 solvers.
* **S6 attempt card:** a 12-row first-match diagnosis table (not reached, skipped easy, skipped wisely, likely guess, marking slip, careless slip, concept gap, time sink, lucky-guess suspect, correct but slow method, correct but hesitant, mastered) with guardrails on the AI ruling. **Minutes saveable = your time - the teacher method's median**, computed by code.

### Memory
| Layer | Contents | Size |
|---|---|---|
| 1. Question card | one row per student per question: facts + class stats + ruling + checks + computed numbers; the compact prompt line is rendered at prompt time, never stored | grows with tests; never sent whole |
| 2. Test summary (code) + insight (AI) | ~600-token summary (overall, time, by section, by format, by concept, skills, behaviour, accuracy by hour, rule-based findings); then one Haiku call reads it plus 12-15 flagged lines (~1.1k tokens) and returns 3-5 ranked issues with evidence, 2 strengths and a short debrief | one per test |
| 3. Profile (fixed size) | `concept_state` (mastery, confidence, trend, status strong/ok/weak/rusty/unknown), `skill_state` (calculation, concept, working habits, presentation, rolled up from the 12 checks), `format_skill`, `section_profile`, `behaviour_trait` (fixed code-defined list), and repair fields on each tracked row | the same size forever (~2-4 KB) |

Update rules: measured-every-test rows blend 70% old / 30% new (only with 5+ questions); concept mastery updates only when the concept appears, with
`alpha = max(0.3, 1/(confidence+1))`, and **fades by time, not by test count** (confidence halves every 60 days unseen; a returning chapter is
"rusty", not "weak", and the strategy blends it with a fallback). **Repair tracking** lives on existing rows, so the profile stays fixed size: each finding has
a `(type, target)` key and a measurable target checked by code; status new -> open -> improving -> resolved (met twice in a row) -> recurring; every action id has a code check ("started with Chemistry?") stored as `action followed`.

### The three AI blocks
| # | Block | When | Calls per 5,000-student test | Input | Output |
|---|---|---|---|---|---|
| 1 | Question ruling (S4) | per triaged question | ~50,000 | photos + question + approaches + labels (~4.7k tokens with 2 photos) | `question_ruling` |
| 2 | Test insight | per student per test | 5,000 | summary + flagged lines (~1.2k) | headline <= 20 words, findings with evidence refs, <= 3 actions from an allowed list |
| 3 | Pre-exam strategy | 24 h before a test | 5,000 | layout + <= 5-test trends + behaviour + active problems "(seen/5, fix not tried)" + weak concepts + last 5 headlines + 3 candidate plans (~1.15k) | picked plan, +-10% adjustments, allowed rules, why in <= 3 lines |

Code builds every prompt from stored rows with a filter and a cap on each line (same rows -> same text -> same `input_hash`), validates every output (schema, allowed values, every number present in the input, plan times add up, permutation, allowed rules) and falls back to a template. The pre-exam planner scores section orders and time boxes in code and sends the best candidates; strategy rules (hard stop at 2.5x the median, answer only if P(correct) > 20% at +4/-1, two passes, keep the first answer unless a specific error is found, arithmetic recheck, written answers first...) fire only with enough evidence across tests.

### Scale and operations
Work is split into small idempotent jobs. **Job workers** (Argo Indexed Jobs, bundles of 100 students, one bulk read and one bulk upsert per pod) run the steps whose work is known up front; **queue workers** (KEDA-scaled Deployments on SQS: chunk, photo, prompt, insight, strategy) run the work that arrives. Argo Workflows orders the stages and holds the barriers. Photo rulings default to **Case A, Bedrock batch inference** (JSONL files of ~20k prompts, half price, plan for up to 24 h); **Case B** is one call at a time through a Redis token-bucket under the tokens-per-minute quota (same-day feedback, small tests), with a hybrid deadline option. A transactional outbox keeps Postgres and SQS consistent; PgBouncer protects Postgres; Karpenter or a fixed node pool supplies nodes. Four limits set the ceiling: Bedrock quotas, batch finish time, the single Postgres write path and students' own networks.

### Cost and timeline (design numbers)
| | 5,000 students | 100,000 students |
|---|---|---|
| System design doc (20 photo questions, 10% Sonnet retries) | ~$72 (~$0.014/student); ~$37 with triage to ~10 photo questions | ~$1,440 (~$720 with triage) |
| AI blocks doc (~50k rulings at 4.7k tokens, ~1% retries) | ~$22 batch / ~$44 one by one | ~$440 / ~$870 |

Timeline for 5,000: 15-minute grace, S1-S3 ~10 minutes, photo deadline close + 2 h, S4 up to a day as batch (~1 h one by one at 4M TPM), summaries and profile minutes, insights minutes, strategies for everyone a few minutes. Storage per test: ~150 MB of chunks, ~18 GB of photos, ~5M event rows.

### Open questions in the design
Does the host provide step-wise reference solutions for every question? What are the account's Bedrock quotas? How long may photos and telemetry be kept (contract, India's DPDP Act)? What confidence threshold balances retry cost against ruling quality (measure on ~100 real rough-work photos)?

## What this demo covers of that design

Legend: **Built** = implemented and exercised by `make demo`; **Simplified** = a working version with less than the design; **Not built** = described in the design only.

| Area | Design | In this prototype | Status |
|---|---|---|---|
| **Principles** | Rules first, AI second; no prompt dumping; generate once; guardrails | All six hold. Code does every number; 3 AI calls; cache keyed `(subject, type, input_hash, prompt_version)` with per-key lock; five pytest guards | **Built** |
| **Question context** | Host sync, versioning, concept taxonomy with parent, reference transcriber, derived `question_stats` and `approach` with embeddings, Redis context bundle, retention | Seeded question bank (130 questions, 30 flat concepts, 4 fixed approach ids each, reference steps as seed text). Class stats computed from the data. No host, versioning, transcriber, embeddings, bundle or retention | **Simplified** |
| **Device and upload** | SQLite/IndexedDB log, 5-minute gzip chunks, direct to S3, link fetched once at start, offline retry | Device simulator with a SQLite log and 5-minute sealed chunks, offline outbox flushed newest-first on reconnect. A link is requested **per chunk** (not once at start) | **Simplified** |
| **Chunk to Postgres** | S3 notice -> SQS -> event writer, idempotent, DLQ after 5 failures | Same flow with MinIO + ElasticMQ; a **polling shim** replaces the S3 notice; idempotent on `(attempt, chunk_no)` and `event_id`; DLQ after 3 | **Built** (shim) |
| **Close-out** | Attempt closer (complete / partial / auto-closed), join with host results, official grade wins, partial attempts out of class stats | Not built: answers are checked against the key straight from the events; there is no `exam_result` table, no closer, no partial handling | **Not built** |
| **Photos** | One link call per student, phone resize to 1008x1344 and blur check, pHash, Laplacian blur/blank (numpy + Pillow; verified identical to OpenCV and imagehash), upright rotation, max 4 per question | One link call (max 4 per question), server-side size/type, blur/blank, pHash duplicates, EXIF rotation. No phone-side resize; images are downscaled to <= 1,024 px when sent to the AI | **Simplified** |
| **S1 facts** | Background time cut out; first-answer time; path labels; skipped vs not reached; position and minute | Time, visits, visit order, final answer, status, review flag, answer changes with direction. **Background time is not subtracted**; skipped and not-reached are one status | **Simplified** |
| **S2 class stats** | correct / answered, quartiles, small-class blending, difficulty bands, complete-telemetry tests only | Median of correct solvers (lower median) over the 200-student background class, in a barrier. `pct_correct` divides by all attempts (not answered); no quartiles, blending or derived difficulty | **Simplified** |
| **S3 triage** | Speed bands (fast < 0.7, very slow > 2.5), guess flag, decisiveness, cap 15, plus 25 fast class solvers per question | `r`, 3 buckets (fast <= 0.6, slow >= 1.5), labels wrong / slow_correct / right_to_wrong / long_skip, selection needs a good photo. **No cap and no fast-solver sampling** | **Simplified** |
| **S4 ruling** | Haiku with photos, retry Sonnet, richer `question_ruling` (work_present, behaviour_read, diagnosis, rationale), batch on Bedrock | Haiku -> Sonnet retry (invalid output or confidence < 0.7), Pydantic validation, `approach_id` must be in the list, guardrails against the logged facts. Schema is the shorter one from the AI-blocks doc, with its own error enum and 12 checks. The seeded students' **recorded replies are synthesised**; a reviewer's own attempt uses **live Claude** through the same code (batch mode was only run against stubs) | **Simplified** |
| **S5 approach timing** | Embedding match to a catalogue, >= 10 solvers | Median per fixed approach id with >= 10 correct solvers; class approach labels come from the simulator | **Simplified** |
| **S6 attempt card** | 12-row diagnosis table, minutes saveable by code | 10 diagnoses (ok, inefficient_method, time_sink, sign/calculation/concept error, careless_guess, changed_right_to_wrong, unclassified_wrong, skipped), AI guardrails, **minutes saveable by code**: `686 s - 176 s = 8.5 min` for att_8812 Q14. No marking-slip, lucky-guess, hesitant or skipped-easy/wisely rows | **Simplified** |
| **Layer 2 summary** | ~600 tokens: format, accuracy by hour, navigation style, marks/min, review follow-through, 8 rule-based findings | Totals, sections (accuracy, time vs class-typical), concepts, diagnosis counts, time sinks (>= 3 min or >= 2x with >= 1.5 min; 5 stored, <= 10 sent), behaviour facts. **No format, by-hour, navigation-style or marks/min parts, and no rule-based findings table** | **Simplified** |
| **Layer 2 insight (AI)** | Summary + flagged lines, evidence-linked findings, allowed action list, checks, template fallback | Prompt of summary lines with ids (~1.2k tokens), headline <= 20 words, findings with evidence refs and `impact_min`, <= 3 actions from an allowed list of 8; **9 code checks**; Haiku -> Sonnet -> template | **Built** |
| **Layer 3 profile** | concept / skill / format / section / trait tables, status strong/ok/weak/rusty, trend, rusty fallback, 70/30 blends, skills rolled up from the 12 checks | Fixed **44 rows per student** (30 concepts, 5 skills, 3 sections, 6 traits); `alpha = max(0.3, 1/(c+1))` for all rows; confidence halves per 60 days; repair fields and statuses; actions judged by code. **No `format_skill`, no strong/weak/rusty statuses, no trend, skills come from diagnoses not from the 12 checks, no 70/30 rule** | **Simplified** |
| **Repair tracking** | `(type, target)` finding keys, measurable targets, status new -> open (2nd test) -> improving -> resolved -> recurring | Same statuses and the 2-clean-tests rule, but `open` on the first problem; actions (not findings) map to rows; "followed" uses proxies (specified approach used, sign-care check, behaviour absent); `drill_concept` is not observable | **Simplified** |
| **AI 3 strategy** | Planner scores orders with fatigue minute, best candidates, 24 h before test, rule library | Planner scores **72 plans** (6 orders x 3 time boxes x 2 caps x 2 endgame rules) with a small documented model, keeps 3; Haiku picks and adjusts +-10%; code validates 11 checks with template fallback; prompt <= 1,500 tokens; plan-vs-actual check unit-tested and dry-run on GT3. **No fatigue-minute model, rusty-chapter blending, P(correct) > 20% rule, two-pass or written-first rules; not scheduled 24 h ahead** | **Simplified** |
| **Prompt building** | Templates, filter + cap per line, `input_hash`, Redis copy | Done by code line by line with caps; builders drop the lowest-priority lines until the prompt fits 1,500 tokens. Postgres cache only (no Redis hot copy) | **Built** |
| **Token proof** | ~1k tokens flat regardless of history | Chart of naive vs Mindmap over 10 tests (21k -> 189k vs 1.1-1.3k), ledger, budget, five guards | **Built** |
| **Orchestration** | Argo Workflows + Indexed Jobs of 100 + barriers | **Step Functions** state machine (`infra/aws/statemachine.py`): Map states of 100 per bundle, S2 and S5 as barrier tasks, tests in order, failures caught and shown on the progress page; the same stages run locally via `orchestrator/run.py` | **Built** (stand-in) |
| **Queue workers and autoscaling** | KEDA on SQS depth, caps from Bedrock quota and Postgres | SQS-triggered **Lambdas** (event writer, photo intake) with a concurrency cap on each trigger and partial-batch retries; locally plain loops on ElasticMQ. No KEDA, no sizing exercise | **Built** (Lambda stand-in for KEDA) |
| **Bedrock batch and on-demand** | JSONL to S3, batch jobs of ~20k, result reader, quotas, hybrid deadline, cross-region | `AI_MODE=batch` uses the Anthropic Message Batches API (write JSONL, submit, poll, read by `custom_id`); `live` has the Redis token bucket. `live` calls are gated by a budget guard with a recorded fallback and a Postgres token bucket in the cloud. **No Bedrock code**, dispatcher, result reader or hybrid deadline | **Simplified** |
| **Operations** | Transactional outbox, PgBouncer, partitioned tables, retention (Parquet, Glacier), DPDP | None | **Not built** |
| **Read model** | Student app reads stored results only | Web app on Cloudflare Pages reading a GET-only JSON API on Lambda (feedback, profile, plan, how-it-works); the exam, uploads and analyse endpoints are the only writes | **Built** |

### Where the design documents disagree with each other
These are worth settling before building the full system; the prototype follows the brief and the AI-blocks doc where they differ.

* **Cost:** the system design says ~$72 per 5,000 students (20 photo questions each, 10% Sonnet retries); the AI-blocks doc says ~$22 batch (~50k rulings, ~1% retries); the scaling doc agrees with the latter. The prototype measures **$18.56** (13.5 rulings per student at ~1.2k tokens, one photo, 1.9% retries) but with smaller prompts than either, so it is a lower-bound illustration, not a confirmation.
* **Ruling schema:** the system design lists `work_present`, `behaviour_read`, `diagnosis`, `rationale`; the AI-blocks doc a shorter schema with `error_type` none / concept / formula / sign / arithmetic / setup / incomplete / unreadable. The three documents (and the prototype) each use a different list of 12 checks.
* **Candidate plans:** "best 2" in the system design, "top 3" in the AI-blocks doc (the prototype keeps 3).
* **Failure handling:** dead-letter after 5 failures in the design; the prototype's queues use 3.
* **Profile blending:** "70% old / 30% new" for measured rows vs `alpha = max(0.3, 1/(confidence+1))` for concepts; the prototype uses the alpha rule everywhere.
* **Insight actions:** the allowed list is `reorder_sections, time_cap, practise_concept, practise_approach, review_last_10...` in the doc and `practice_method, timebox, recheck_signs, start_strongest, final_review, no_blind_guess, keep_first_answer, drill_concept` in the prototype.

### Suggested next steps to close the gap
1. Real host integration: `exam_result`, attempt closer, provisional-vs-official grading, background-time subtraction.
2. Reconcile one ruling schema and one 12-check list, roll the checks up into the four skills, add `format_skill` and strong/weak/rusty statuses.
3. Layer 2: format, accuracy-by-hour, navigation style, marks/min and the rule-based findings table; fatigue minute for the planner.
4. S3/S5: fast-solver sampling across the class, embedding-based approach discovery (replacing the simulator's class labels with real rulings).
5. Bedrock batch dispatcher and result reader, KEDA/Argo manifests, Redis context bundle and hot cache, outbox, retention.
6. Measure confidence threshold and ruling accuracy on ~100 real rough-work photos; replace the synthesised fixtures with real model output.

## Architecture

The design's architecture diagram is in Eraser: **[Student Mindmap architecture on Eraser](https://app.eraser.io/workspace/Cj8s1Y1z0kkw9RTk84QT)** (a private workspace link: it needs an Eraser login with access). The first two diagrams below are a remake in Mermaid so they render here on GitHub; they were drawn from the written design in `docs/` (the Eraser file itself could not be opened to copy from), so compare them with the Eraser version if they differ. How the prototype maps onto them is in [docs/architecture-mapping.md](docs/architecture-mapping.md), which also has a diagram of the prototype's own data flow. Diagram 3 shows what is actually deployed.

#### Diagram 1 · The pipeline: 9 steps, only 3 call an AI

```mermaid
flowchart TB
  classDef ai fill:#fde68a,stroke:#b45309,color:#1f2933,stroke-width:2px
  classDef code fill:#e6f4f1,stroke:#0f766e,color:#1f2933
  classDef store fill:#eef2f7,stroke:#52606d,color:#1f2933

  HOST[("Host exam module<br/>questions, keys, tags,<br/>reference solutions, layout")]:::store
  subgraph P1["1 · Question context (test published)"]
    CTX["Context sync<br/>+ stats + bundle"]:::code
  end
  subgraph P2["2 · Ingestion (during and right after the test)"]
    DEV["Device log<br/>5-min gzip chunks"]:::code
    PHO["Rough-work photos<br/>(after the exam)"]:::code
    ING["Event writer · photo intake<br/>attempt closer · join with results"]:::code
  end
  subgraph P3["3 · Analysis (after close)"]
    S1["S1 facts"]:::code --> S2["S2 class stats<br/>(barrier)"]:::code --> S3["S3 triage"]:::code
    S3 --> S4["S4 question ruling<br/>AI 1 · Haiku 5.5 vision<br/>retry: Sonnet 5.5"]:::ai
    S4 --> S5["S5 approach timing<br/>(barrier)"]:::code --> S6["S6 attempt card"]:::code
  end
  subgraph P4["4 · Memory (once per test)"]
    L2["Layer 2 summary"]:::code --> INS["Test insight<br/>AI 2 · Haiku 5.5"]:::ai --> L3["Layer 3 profile<br/>(fixed size)"]:::code
  end
  subgraph P5["5 · Prompts (on schedule)"]
    PLAN["Planner: score plans"]:::code --> STR["Pre-exam strategy<br/>AI 3 · Haiku 5.5<br/>24 h before the test"]:::ai
  end
  PG[("Postgres: the record<br/>S3: chunks and photos")]:::store

  HOST --> CTX --> S1
  DEV --> ING
  PHO --> ING
  ING --> S1
  S6 --> L2
  L3 --> PLAN
  STR -. "plan vs actual sets<br/>'action followed'" .-> L3
  P3 -.- PG
  P4 -.- PG
```

#### Diagram 2 · Where it runs: exam traffic goes to S3, everything else is queues and jobs

```mermaid
flowchart TB
  classDef ai fill:#fde68a,stroke:#b45309,color:#1f2933,stroke-width:2px
  classDef store fill:#eef2f7,stroke:#52606d,color:#1f2933
  classDef run fill:#e6f4f1,stroke:#0f766e,color:#1f2933
  classDef ctl fill:#ede9fe,stroke:#6d28d9,color:#1f2933

  APP["Student app<br/>(host exam app + telemetry SDK)"]
  API["Upload-link API<br/>(one link call per student)"]:::run
  APP -- "1 pre-signed link" --> API
  APP == "chunks every 5 min<br/>photos after the exam" ==> S3[("S3<br/>chunks · photos<br/>context bundles")]:::store

  S3 -- "ObjectCreated" --> QC[["SQS chunk queue"]]:::store
  S3 -- "ObjectCreated" --> QP[["SQS photo queue"]]:::store
  QC --> EW["Event writer pods<br/>(KEDA-scaled)"]:::run
  QP --> PI["Photo intake pods<br/>pHash · blur · blank<br/>(KEDA-scaled)"]:::run
  EW --> PG
  PI --> PG

  subgraph CLUSTER["Kubernetes cluster"]
    ARGO{{"Argo Workflows<br/>one run per test<br/>barriers at S2, S5, end of S4"}}:::ctl
    JOBS["Indexed Jobs · bundles of 100<br/>S1 S2 S3 S5 S6 · summary · profile · planner"]:::run
    KEDA{{"KEDA<br/>scales queue workers on backlog"}}:::ctl
    AIW["AI workers<br/>(Case B: prompt, insight, strategy queues)"]:::run
    DISP["Batch dispatcher + result reader<br/>(Case A)"]:::run
    ARGO --> JOBS
    ARGO --> DISP
    KEDA -.-> EW
    KEDA -.-> PI
    KEDA -.-> AIW
  end

  JOBS <--> PG[("Postgres + PgBouncer<br/>system of record · read replica")]:::store
  JOBS --> QR[["SQS prompt, insight, strategy queues"]]:::store --> AIW
  AIW --> PG
  DISP -- "JSONL per ~20k prompts" --> BR["Amazon Bedrock<br/>Haiku 5.5 · Sonnet 5.5<br/>batch inference · on-demand"]:::ai
  AIW -- "through the rate limiter" --> BR
  RED[("Redis<br/>context bundle · hot cache<br/>token-bucket rate limiter · per-key locks")]:::store
  JOBS -.-> RED
  AIW -.-> RED
  BR --> PG
  PG --> READ["Student app reads stored results only<br/>(Redis in front for hot rows)"]:::run
```

Amber boxes are the only AI calls. Purple hexagons are the controllers: Argo decides what runs next for job workers, KEDA sets pod counts for queue workers.

**Prototype to production**

| Prototype piece | Production |
|---|---|
| `event_writer.py`, `photo_intake.py` (queue loops) | KEDA-scaled queue workers on SQS |
| `stage run_bundle(test, attempt_ids)` (bundles of 100) | Argo Indexed Jobs |
| `orchestrator/run.py` + `stages.py` | Argo Workflow (ordered stages, barriers) |
| MinIO / ElasticMQ / Redis | S3 / SQS / ElastiCache |
| `AI_MODE=batch` / `live` | Case A (batch, 50% price) / Case B (on-demand, rate limited) |

#### Diagram 3 · What is actually deployed (the latest approach, live now)

This is the running system, not the design: the same pipeline as Diagram 1, on real AWS services, Neon and Cloudflare Pages. Solid arrows are the exam path, dashed arrows are the analysis path.

```mermaid
flowchart LR
  classDef ai fill:#fde68a,stroke:#b45309,color:#1f2933,stroke-width:2px
  classDef run fill:#e6f4f1,stroke:#0f766e,color:#1f2933
  classDef store fill:#eef2f7,stroke:#52606d,color:#1f2933
  classDef ctl fill:#ede9fe,stroke:#6d28d9,color:#1f2933

  subgraph BR["Student's browser"]
    WEB["Web app (Vite)<br/>Cloudflare Pages<br/>exam, telemetry panel,<br/>feedback, plan, how it works"]:::run
  end

  subgraph AWS["AWS ap-south-1 (no VPC, no NAT)"]
    APIGW["API Gateway HTTP API<br/>10 req/s throttle"]:::ctl
    API["Lambda mindmap-api<br/>FastAPI + Mangum<br/>upload links, start, analyse,<br/>read endpoints"]:::run
    S3T[("S3 telemetry<br/>5-min gzip chunks")]:::store
    S3P[("S3 photos")]:::store
    QC["SQS chunk queue + DLQ"]:::ctl
    QP["SQS photo queue + DLQ"]:::ctl
    EW["Lambda event-writer<br/>idempotent, cap 5"]:::run
    PI["Lambda photo-intake<br/>blur and duplicate check, cap 3"]:::run
    SFN["Step Functions<br/>mindmap-pipeline<br/>Map bundles of 100<br/>barriers at S2 and S5"]:::ctl
    ST["Lambda mindmap-stage<br/>S1 to S6, summary,<br/>insight, profile, strategy"]:::run
    SSM["SSM Parameter Store<br/>DB URL, Anthropic key,<br/>demo code"]:::store
  end

  NEON[("Neon Postgres<br/>32 tables, the record<br/>plus cache, locks, rate limits")]:::store

  subgraph AIB["AI provider layer (server side only)"]
    GUARD["Budget guard<br/>$0.25 a day, per-visitor limits,<br/>token ledger"]:::ctl
    HAIKU["Claude Haiku 5.5<br/>ruling, insight, plan"]:::ai
    SONNET["Claude Sonnet 5.5<br/>retry only"]:::ai
    REC["Recorded replies<br/>fallback"]:::store
  end

  WEB -->|"1 upload link, start, analyse"| APIGW --> API
  WEB ==>|"2 presigned PUT"| S3T
  WEB ==>|"2 presigned PUT"| S3P
  S3T -->|"ObjectCreated"| QC --> EW --> NEON
  S3P -->|"ObjectCreated"| QP --> PI --> NEON
  API -->|"analyse: start execution"| SFN
  SFN -.-> ST
  ST -.-> NEON
  ST -.-> GUARD
  GUARD --> HAIKU
  HAIKU -. "invalid or low confidence" .-> SONNET
  GUARD -. "over budget or error" .-> REC
  API -->|"read: feedback, profile, plan"| NEON
  SSM -. "read at cold start" .-> API
  SSM -.-> ST
  WEB -->|"3 progress polling"| APIGW
```

How a reviewer's attempt flows: (1) the browser asks the API for upload links and sends 5-minute telemetry chunks and photos **straight to S3**, so exam traffic never touches a server; (2) S3 events feed SQS, and the two worker Lambdas write idempotently to Neon; (3) "Close upload window and analyse" starts one Step Functions execution, whose stage Lambda runs S1 to S6, the summary, insight, profile and strategy, calling Claude only for the three AI stages through the budget guard; (4) the browser polls the progress endpoint and then reads the feedback and plan from the read API. Secrets stay in SSM and never reach the browser.

## Data and memory schema (details: [docs/schema.md](docs/schema.md))

Raw: `attempt`, `telemetry_chunk`, `attempt_event`, `rough_work_ref`. Reference: `tenant`, `student`, `test`, `question`, `approach`.
Layer 1: `question_fact`, `class_stat`, `triage`, `ai_ruling`, `class_approach`, `approach_timing`, `question_card`.
Layer 2: `test_summary`, `test_insight`. Layer 3 (fixed 44 rows per student): `concept_state`, `skill_state`, `section_profile`,
`behaviour_trait`, `profile_snapshot`. Strategy: `strategy_plan`. AI and ops: `ai_cache`, `token_ledger`, `stage_run`, `analysis_progress`, and the cloud-only `kv_seen`, `ai_lock`, `rate_bucket`, `usage_limit`.

* Events -> 30 question cards -> ~1.2k tokens of summary lines -> a profile of 30 concepts + 5 skills + 3 sections + 6 traits.
* Blending: `alpha = max(0.3, 1/(confidence+1))`; confidence halves every 60 days; tests are applied in order per student (out of order is refused).
* Every threshold lives in [config/rules.yaml](config/rules.yaml).

## Token budget (details: [docs/token-budget.md](docs/token-budget.md))

| Call | Model | Avg input | Avg output | Per student per test |
|---|---|---|---|---|
| 1 ruling (photo + one question) | Haiku 5.5 (Sonnet 5.5 on retry) | 1,159 | 243 | 13.5 calls* |
| 2 insight (summary lines, <= 1,500) | same | 1,096 | 500 | 1 |
| 3 strategy (profile + candidates, <= 1,500) | same | 1,418 | 255 | 1 |

One 5,000-student test is about 22k tokens per student, **about $18.56 in batch mode** or $37.04 live.
\*Assumption: copied from the three heavy persona students; a real cohort has fewer wrong answers with photos.

## The five guards (`make guards`, `tests/test_guards.py`)
(a) no prompt contains raw event rows, event ids or base64 · (b) insight and strategy prompts <= 1,500 tokens after 10 tests, and flat ·
(c) an `approach_id` outside the list is rejected · (d) re-running the pipeline makes no new AI calls · (e) a duplicate chunk is ignored.

## Known limits (read before judging the numbers)

* **Recorded AI output is synthesised.** With no API key, the replayable "model replies" in `fixtures/` are generated from the
  simulator's ground truth (rulings), from each attempt's own summary (insights) and from the planner's candidates (strategies).
  Each file says so in its `source` field. The pipeline, validation and guardrails are real; the model's judgement is not.
  A reviewer's own attempt is different: in the deployed app it goes to **live Claude** (Haiku 5.5, Sonnet 5.5 on retry) behind the budget guard, and the ledger
  records the real token usage. Batch mode follows the Message Batches docs but was only tested with stubs. If live AI is unavailable or over budget, a new attempt has
  no recorded replies, so its insight and plan come from the code template and the AI ruling stage says so.
* **Lessons from the first real cloud run (all fixed, each with a test):** the Lambda package must keep package metadata (the Anthropic SDK reads it at import);
  saving a replay fixture must be best-effort (Lambda's disk is read-only); a fallback template must never be cached; re-analysing a test that is not "taken" yet
  must not rebuild the profile from nothing; and INFO logs must be visible on Lambda.
* **No `temperature` is sent.** The brief asks for temperature 0, but Claude Sonnet 5.5 rejects the parameter and Haiku 5.5 says to omit it.
  Determinism comes from the cache and the fixtures.
* **Token counts are estimates in recorded mode** (a deterministic offline estimator); live and batch log real API usage.
* **Photos and stems.** Aarav's Grand Test 1 Q14 photo shows substitution on a *different* integral than the question's. The seeded story ("8.5 min saveable")
  works because its ruling is recorded; a live model correctly says `off_topic` (seen once: confidence 0.1). Kabir's homework Q14 has a real king's-property photo that
  matches its question. See `photos/README.md` and `demo.md`.
* **Everything on the live site is a prototype of the design**: the access code gates only the endpoints that start AI work; the report pages and read
  endpoints are public by design (they show seeded data and unguessable attempt ids). Cloud latency: telemetry reaches the database 20 to 70 s after an upload,
  and a first request after idle takes a few seconds (cold start, database in another region).
* **Account limits:** the AWS account allows only 10 concurrent Lambdas, so each Map state runs 2 at a time and the workers are capped; a busy demo queues rather than fails.
* **Class approach labels are simulator truth**, standing in for batch AI rulings on 200 class students' photos.
* **Profiles and insights exist for the 3 personas only** (the class is used for medians).
* **The strategy scorer is a small, documented model** (`strategy/scorer.py`). When every section fits its box, plans differ by under a mark
  and the AI breaks ties on habits. Plan-vs-actual (`strategy/follow.py`) is unit-tested and runs for real on the 5-minute coaching demo (sample plan = Aarav's GT4 plan scaled down); GT4 itself is never taken.
* **Some "followed" judgements are proxies** (for example the sign-care check for `recheck_signs`); `drill_concept` is not observable.
* **Tokens vs tests**: tests 1-4 are the real pipeline, 5-10 simulate the same persona through the same code in memory.
* Question stems are real only for Q4, Q11, Q14, Q17 and Q19; the other 25 are placeholders with random answer keys.
* Time on a question includes time the app was in the background. MinIO's web console is absent from the frozen MinIO image used locally.

## What production adds

Real S3 event notifications (the polling shim goes away), KEDA autoscaling and DLQ alarms, Argo with per-bundle retries, partitioned
and archived `attempt_event`, per-tenant isolation and auth, subtracting background time, handling device clock drift beyond `mono_ms`,
a labelled evaluation set to measure ruling accuracy and recalibrate thresholds, PII/retention policy for photos, observability on the ledger
(cost and cache hit alerts), Bedrock or direct batch at cohort scale, and a validated (not hand-set) strategy model.

## Layout

```
config/rules.yaml   every threshold          db/migrations/  SQL, one file per table group     seed/       question bank, personas, simulators
mindmap/common      db, s3, queue, redis     mindmap/ingestion  upload API, device sim, writers  mindmap/analysis  S1-S6
mindmap/ai          client, limiter, cache, ledger, prompts   mindmap/memory  Layer 2 and 3     mindmap/strategy  planner, scorer, validator
mindmap/orchestrator  stage runner, bundles   mindmap/api  JSON API and local pages    scripts/  demo, token chart, cloud checks    docs/  schema, mapping, budget, design
web/  exam and report app (Vite)   handlers/  Lambda entry points   infra/aws, infra/cloudflare  deploy and destroy scripts   demo.md  tester's guide
fixtures/  recorded AI replies   photos/  real and placeholder   tests/  mirrors mindmap/
```

