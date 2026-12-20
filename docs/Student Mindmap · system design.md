# Student Mindmap · system design

Dec 20, 2026 · @Hitesh

## Summary

The Student Mindmap turns each student’s exam telemetry and rough-work photos into a small, structured memory that an AI reads to give post-exam feedback and a pre-exam test-taking strategy. It is designed from Brillianse’s side: Brillianse sells to institutions, and the student is the user.

Key decisions:

- **Rules first, AI second.** Code computes every fact, class statistic, triage choice and number. The AI is used only where judgement is needed: one Claude Haiku 5.5 call per triaged question, one per student per test, one per student before a test.
- **No prompt dumping.** Memory has three layers: question card, test summary, fixed-size profile. Prompts carry conclusions and 5-test trends, about 1k tokens whatever the history length.
- **Local-first telemetry.** Events go to an on-device log and upload every 5 minutes straight to S3, so our servers carry almost no exam-time traffic.
- **Postgres is the record, SQS is the work.** Stateless workers pull jobs from queues and autoscale on queue depth; photo rulings run as Bedrock batch inference.
- **Generate once, serve forever.** Every AI output is stored and served from storage, so a student always sees the same answer and no tokens are wasted.
- **Cost.** About $72 per test for 5,000 students (about $0.014 per student), and about $1,440 for 100,000 students.

## Problem, scope and assumptions

The problem asks for a system that models a student’s learning behaviour, problem-solving patterns and weak areas across mocks, exams and homework. It has three functions: ingest telemetry plus rough-work photos, give granular post-exam feedback, and recommend a personalised pre-exam strategy. The scored constraint is token efficiency: no raw logs, rough work or history dumped into prompts.

### Scope, read strictly

| Bucket | Items |
| --- | --- |
| Explicitly required | Telemetry + rough-work ingestion; behaviour model (pacing, navigation, answer changes, fatigue, method efficiency); feedback on conceptual mistakes, slow methods and time sinks; a test-taking strategy (section order, time boxes, question selection); compact memory and prompts |
| Necessarily implied | Per-question answer key and concept tags (for “conceptual mistake”); a light concept taxonomy (the common key that lets insights accumulate); the test layout (sections, duration, marking) |
| Out of scope, noted as extensions | Syllabus and coverage tracking, practice-set generation, teacher, parent and director views, a question bank product |

“Weak areas” is defined as two kinds: conceptual (concept tags) and behavioural (patterns). Both are first-class in the student model.

### Locked assumptions

1. The platform’s exam and grading module, called “the host” in this doc, owns questions, grading and marks; Mindmap is part of the same platform. The host provides question text, answer key, concept tags, a teacher’s reference solution and the test layout.
2. If a chapter appears in a test, it has been taught. Coverage is not tracked.
3. Expected time, difficulty and approach timings are not given; they are derived from the class’s data.
4. During the exam we collect only behaviour telemetry. The host saves answers and grades them.
5. After the exam, students upload rough-work photos per question straight to our S3 bucket, with pre-signed links from our upload-link API. Everything Mindmap processes, it stores itself.
6. Telemetry feeds feedback, not marks, so anti-cheating integrity checks are out of scope.
7. Design load: 5,000 students in one test is the normal case; 100,000 is the stress case.

## Architecture overview

The system runs in five phases, each writing to Postgres and S3 and handing work to the next phase through a queue. Only three places call an AI model.

1. **Question context (when a test is published).** Sync questions, keys, tags, reference solutions and layout from the host; transcribe a handwritten reference once.
2. **Ingestion (during and right after the test).** The device logs events locally and uploads a file every 5 minutes to S3; after the exam, rough-work photos go to S3 too. After close, an ingestion job joins the events with the exam results.
3. **Analysis (after the test closes).** Stages S1 to S6 build facts, class stats, triage, one AI ruling per triaged question, approach timings and one attempt card per question.
4. **Memory (once per test).** Cards roll up into a test summary plus one AI test insight, then blend into a fixed-size student profile.
5. **Prompts (on schedule).** The post-exam insight is ready when analysis ends; the pre-exam strategy is generated 24 hours before the next test.

*Diagram: Three of nine steps call an AI; the rest is code (pipeline · 9 steps, 3 AI calls)*

Every step reads and writes Postgres; raw chunk files and rough-work photos stay in S3. The highlighted steps are the only AI calls.

*Diagram: Exam traffic goes to S3; Argo jobs and queue workers do the rest (AWS architecture · components and what calls what)*

During the exam only the upload-link API and S3 see traffic. After close, Argo Workflows runs each stage as Kubernetes Jobs and KEDA-scaled queue workers take SQS messages; workers read photos from S3, call Bedrock and write to Postgres; the student app reads stored results only.

Visual walkthroughs with one student’s data: [data walkthrough whiteboard](https://claude.ai/artifact/LXnuHuNtFg3vWgEsNybs7L) (schemas and example rows) and [architecture whiteboard](https://claude.ai/artifact/Tycr4jK4kGVHU7pA5jsQXo) (components and flows).

## Question context (shared data)

Question context is the ruler every student’s data is measured against: what each question is, how the test is laid out, and how the class performed. It is shared by all students of an institution and stays small (about 0.5 GB per institution per year), so it never needs archiving pressure.

### Data model (Postgres)

| Table | Source | Key fields | Used by |
| --- | --- | --- | --- |
| concept | host | concept\_id, tenant\_id, host\_ref, name, parent\_id (optional, for chapter roll-up) | grouping, mindmap view, insight keys; the LLM sees only names |
| question | host | question\_id, tenant\_id, host\_ref, version, format (mcq / numerical / subjective), content (JSONB blocks: text, LaTeX, image key), answer\_key (JSONB) | right/wrong, the S4 ruling call |
| question\_concept | host | question\_id, concept\_id | tags; one question can carry several concepts |
| assessment | host | assessment\_id, kind (homework / mock / exam), timed, duration\_min, sections, marking (JSONB), opens\_at, closes\_at, status, optional portion | ingestion checks, strategy |
| assessment\_question | host | assessment\_id, position, question\_id, section\_no, marks | order and sections |
| reference\_solution | host, transcribed once if handwritten | question\_id, steps (JSONB), method name, source | the S4 ruling call |
| question\_stats | derived | question\_id, attempts, correct\_rate, difficulty, median\_time\_correct\_s, sample\_n, computed\_at | triage, “time vs class” numbers |
| approach | derived | approach\_id, question\_id, label, description, times\_seen, median\_time\_correct\_s, embedding | “approach X saves N minutes” |

Question content varies (text, images, audio, options or none), but the relationships are fixed and heavily queried. So content lives in JSONB, relationships in tables, and media in S3 with only the key in Postgres. A separate NoSQL store would mean two systems to keep in sync.

### How it is filled

- **Flow A, test published:** host → context sync (upserts by host\_ref; an edited question becomes a new version, the old one kept) → reference transcriber (Claude Sonnet 5.5 vision, once per question, only if the reference is a handwritten photo) → Postgres.
- **Flow B, test closed:** stats job computes difficulty and median times from timed tests only; approach timings come later from the S4 rulings (S5).
- **Context bundle:** at close, one bundle per test (questions, keys, references, approaches, stats, about 2 MB) goes to Redis. Each worker fetches it once and keeps it in memory, so 5,000 students cause one Postgres read, not 450,000.

### Retention

| What | Kept hot | Then |
| --- | --- | --- |
| Questions, tags, derived rows | Postgres while the institution is a customer | deleted when it leaves; student history points to them, so never archived |
| Assessments | current and last academic year | exported to S3 as Parquet with a stub row; Glacier after a year |
| Question images | S3 Standard | Infrequent Access after 90 days |
| Context bundles | Redis while analysis runs | expire 7 days after analysis |

## Ingestion during and right after the test

During the exam, raw data goes only to the device and to S3; workers copy it into Postgres in the background. The only server call during the exam is one upload-link request per student.

### During the exam

1. **Telemetry SDK** inside the host's exam app turns each action into an event.
2. **Local event log** (SQLite / IndexedDB) writes every event to disk at once, so a crash or dead battery loses nothing.
3. **Chunk uploader** gzips the new events every 5 minutes and at submit, and uploads the file straight to S3 with a pre-signed link fetched once at exam start (one path each, size cap, short expiry). Offline, it keeps the file and retries.

Event types: attempt\_started, attempt\_submitted, question\_entered, question\_left, answer\_set, answer\_cleared, marked\_for\_review, unmarked, app\_backgrounded, app\_foregrounded, connection\_lost, connection\_restored.

| event\_log field | Type | Example |
| --- | --- | --- |
| seq\_no | INTEGER, primary key | 188 |
| event\_id | UUID, used to drop duplicates | 7f3c…a1 |
| attempt\_id | TEXT | att\_8812 |
| type | TEXT, one of the event types | answer\_set |
| question\_id | TEXT, empty for whole-test events | Q14 |
| client\_ts | epoch ms, phone clock | 11:27:50.000 |
| mono\_ms | ms since attempt start, a monotonic timer that cannot jump | 5,270,000 |
| payload | JSON | {"value":"B","prev":"A"} |

A chunk file is named tenant/test/attempt/seq-range (for example t7/gt3/att\_8812/000190-000260.json.gz, about 6 KB), so a re-upload simply overwrites it. It carries attempt\_id, chunk\_no, first and last seq, device info, the events, and a final flag on the submit chunk.

### After the test closes

1. S3 posts a notice per new file to the **chunk queue** (SQS, with a dead-letter queue).
2. The **event writer** parses each file, checks the schema, drops duplicate event\_ids and batch-inserts into Postgres.
3. At close plus 15 minutes, the **attempt closer** checks seq gaps across chunks and marks each attempt complete, partial (device lost) or auto-closed (no submit). Partial attempts are analysed but left out of class stats.
4. The **ingestion job** joins the events with the exam results and the photo rows. If answers differ, the official result wins and the telemetry is flagged.

| Postgres table | One row per | Holds |
| --- | --- | --- |
| attempt | student per test | status, telemetry complete / partial, last\_seq, device |
| attempt\_event | event (append-only, partitioned by day) | the event fields plus received\_at |
| telemetry\_chunk | chunk file | s3\_key, seq range, parsed / rejected |
| exam\_result | student per question | final answer, is\_correct, marks, source (provisional key / official) |
| rough\_work\_ref | photo | photo\_uri in our S3 bucket, uploaded\_at, quality; written when each photo lands |

Rough-work photos are uploaded per question after the exam, straight to our S3 bucket with pre-signed links from the upload-link API, resized on the phone to 1008×1344 px. S3 notifies a photo queue, and a worker writes one rough\_work\_ref row per photo.

### Why 5-minute chunks instead of streaming events

|  | Stream every 10 s through our API | 5-minute chunks straight to S3 |
| --- | --- | --- |
| Requests to our API, 5,000 students | about 500 per second | about 0 (one link request at start) |
| Requests to our API, 100,000 students | about 10,000 per second | about 0 |
| Backend down during the exam | phones must buffer anyway | nothing lost: files wait in S3, notices in SQS |
| Data lost if a device dies | 10 seconds | up to 5 minutes |
| Live dashboards | possible | not without a heartbeat |

Analysis only starts after the test closes, so freshness buys nothing and the chunk design removes our servers from exam-time traffic.

## Analysis after the test

Six stages turn events and photos into one labelled card per question. Only S4 calls an AI model; everything else is code over Postgres, including the checks on what the AI returns.

| Stage | Grain | Starts when | Output (att\_8812, Q14) |
| --- | --- | --- | --- |
| S1 Question facts | per student | close + 15 min grace | 2 visits (2m57s, 8m00s), 10m57s, A→B, correct |
| S2 Class stats | per test, waits for every S1 | all S1 done | median 2.5 min when correct, 58% correct |
| S3 Triage | per student | S2 done | Q14 picked: 4.4× the median, answer changed |
| S4 Question ruling (AI) | per question | S3 done and photo-upload deadline passed | substitution, correct, hesitant → correct but slow method |
| S5 Approach timing | per test, waits for every S4 | all S4 done | king’s property 2.5 min, substitution 9 min |
| S6 Attempt card | per student | S5 done | correct but slow method, about 8.5 min saveable |

**Provisional correctness.** Host grading can take days, so MCQ and numerical answers are checked against the answer key right after close. When official results arrive, the host wins; an answer-key change re-runs only S1, S2 and S6, never the photo rulings. Subjective answers wait for host grades.

**Triage** reads photos only where they add something: wrong, slower than 1.5× the median, or answer changed, plus a small sample of fast correct solvers per question so the fast approach is discovered.

### S4: one AI ruling per question

One Claude Haiku 5.5 request per triaged question carries all of that question’s photos and its rule labels together, so the AI reads work and behaviour in one go. Raw events are never sent.

| Part of the request (Q14) | Tokens |
| --- | --- |
| Instructions, label lists, the 12 checks, output format | \~400 |
| Question text and options | \~150 |
| Teacher’s reference steps | \~150 |
| Known approaches (king’s property, substitution) | \~50 |
| Rule labels: very slow (4.4×), revisited, changed A→B, marked B, correct | \~60 |
| 2 photos at 1008×1344 px, labelled Image 1 and Image 2 | 3,456 |
| Output: JSON ruling with checks | \~330 |

Several photos for one question go in the same request (at most 4). Duplicates are caught by a perceptual hash, blurry or blank pages by an OpenCV check, and sideways photos are turned upright before resizing.

### What comes back: question\_ruling

| Field | Values | Q14 |
| --- | --- | --- |
| work\_present | none / partial / full | full |
| work\_matches\_marked | yes / no / unclear | yes |
| work\_matches\_key | yes / no / unclear | yes |
| approach\_id | from the approach list, or new | substitution |
| error\_type | none / concept / calculation / misread / incomplete | none |
| error\_step | reference step number, or empty | empty |
| behaviour\_read | decisive / hesitant / guessing / rushed / stuck | hesitant |
| diagnosis | fixed list: mastered, slow method, concept gap, careless slip, likely guess, time sink | correct but slow method |
| rationale | one sentence, at most 40 words | correct by substitution; came back after 8 min to switch A→B |
| checks | 12 work-quality checks | arithmetic ok, self\_check no, legibility clear |
| confidence | 0 to 1 | 0.91 |

### The 12 work-quality checks

| Check | Looks for | Rolls up into skill |
| --- | --- | --- |
| arithmetic | adding, multiplying, simplifying | calculation |
| signs | a + turned into −, a lost negative | calculation |
| algebra | expanding, cancelling, rearranging | calculation |
| copying | a number copied wrong from the question or line above | calculation |
| units | units and dimensions carried through | calculation |
| formula\_recall | the right formula, remembered correctly | concept |
| concept\_application | the right idea used in the right place | concept |
| step\_completeness | no big jumps between lines | working habits |
| self\_check | substituted back or checked the answer | working habits |
| diagram | drew a figure where one helps | working habits |
| legibility | could a teacher read it | presentation |
| layout | work in order down the page, or scattered | presentation |

A check is marked a slip only when the slip is visible; otherwise “not seen”, never guessed. Skills cut across chapters, which is how “weak at calculation” is caught in integrals, kinematics and stoichiometry alike.

### Guardrails in S6

- The diagnosis must fit the facts: no “rushed” at 4.4× the median, no “concept gap” on a correct answer.
- Work that reaches π/4 while A was marked stays a marking slip, whatever the AI says.
- A ruling that fails a check or has confidence below 0.7 falls back to the rule-only label; low-confidence rulings are retried once on Claude Sonnet 5.5.
- Minutes saveable are computed by code after S5, never by the AI. Questions with no photo get a rule-only card.

### Why one vision call, not OCR plus a cheap text model

| Option, per 100k-student exam | Reading the photo | Reasoning | Total |
| --- | --- | --- | --- |
| Haiku 5.5 reads photos + rule labels in one call (chosen) | same call | same call | about $460 batch, plus retries |
| Textract OCR, then DeepSeek v3.2 | about $2,340 | about $2,740 | about $5,000, and arrows, diagrams and crossed-out work are lost |
| Textract OCR, then Haiku on the text | about $2,340 | about $235 | about $2,575, same loss of layout |

## Student memory

Memory has three layers that shrink as they go up. Layers 1 and 2 grow with tests but are never sent whole to an AI; layer 3 stays the same size forever and is what prompts read.

### Layer 1: question\_attempt\_card

One Postgres row per student per question: facts + class stats + AI ruling + checks + computed numbers. The compact line an AI may see is rendered from the row at prompt time, never stored as text:

```
Q14 | Def. integrals | MCQ | correct | 11.0m vs 2.5m (4.4x) | substitution (teacher: king's) | 2 visits, A→B
```

### Layer 2: test summary (code) and test insight (AI)

**Step A, code.** The summariser groups all cards of a test into an exact summary of about 600 tokens, stored as test\_summary JSONB:

| Part | att\_8812, Grand Test 3 |
| --- | --- |
| Overall | 70 attempted, 48 right, 22 wrong, 20 skipped (6 the class found easy), 170 of 360 |
| Time | 178 of 180 min; 52 min on wrong answers; time sinks Q14 11 min, Q52 9 min, Q71 8 min |
| By section | Maths first: 55%, 0.7 marks/min; Physics: 62%, 1.1; Chemistry last: 80%, 1.9 |
| By format | MCQ 70%, 1.1× the median; numerical 45%, 1.6×; 4 likely guesses; −9 marks |
| By concept | Definite integrals 3 of 5, slow method; Rotational motion 1 of 4, concept gap |
| Skills | calculation slips on 7 of 22 wrong answers; no self-check on 18 of 25 photos |
| Behaviour | skip-and-return; 2 wrong→right and 3 right→wrong changes; accuracy by hour 75%, 66%, 41% |
| Findings (rules) | 22 min lost in 3 time sinks; 3 right→wrong changes cost 15 marks; accuracy falls in hour 3 |

**Step B, AI.** One Haiku call per student reads the summary plus only the 12 to 15 flagged question lines (about 1.1k tokens). It connects patterns code cannot, such as “wrong answers cluster in hour 3 on numericals, mostly sign or arithmetic slips”. Output, stored as test\_insight: 3 to 5 ranked issues with category, evidence (question ids and numbers from the summary) and severity, 2 strengths, and a short debrief for the student.

All detail stays in the data: the student’s screens chart time per question, accuracy by hour and sections straight from the cards, and each AI issue links to its evidence questions.

### Layer 3: student profile (fixed size)

| Table | One row per | Holds | Update rule (once per test) |
| --- | --- | --- | --- |
| concept\_state | concept | mastery 0–1, confidence, last seen, trend, common error, teacher-method rate, status strong / ok / weak / rusty / unknown | only when the concept appears: 70% old + 30% new outcome (correct and efficient 1.0, correct but slow 0.7, careless slip 0.5, concept gap 0) |
| skill\_state | skill (calculation, concept, working habits, presentation) | issue rate, evidence, trend, concepts most affected | 70/30 blend, over questions with readable work |
| format\_skill | format | accuracy, speed vs class, guess rate and accuracy, negative-marking losses | 70/30 blend |
| section\_profile | subject or section | accuracy, marks per minute, minutes per question, usual position, time share vs target | 70/30 blend |
| behaviour\_trait | trait from a fixed, code-defined list (order, time, selection, review, endgame, work style, focus) | strength, seen in last 5 tests, last seen | each test marks the trait 1 or 0 by its detection rule, then 70/30 blend; active at strength ≥ 0.5 and seen in ≥ 2 of the last 5 |
| repair fields (on the concept, skill, section and trait rows) | tracked row | times seen, met streak, status new / open / improving / resolved / recurring, last action, action followed | code after each test: target met → streak + 1; missed → streak 0; resolved after 2 met in a row; recurring if missed after resolved |

### Two kinds of fading

- **Measured in every test** (pacing, fatigue, section speed, format accuracy): each test counts 30%, so the last 5 tests carry about 83% of the value; the 6th back counts about 5%.
- **Concept mastery:** updated only when the concept appears, and it fades by time, not test count. Confidence halves every 60 days unseen; mastery itself is not overwritten.

**A chapter back after months.** Rotational motion: mastery 0.72 from 6 questions, last seen 120 days ago. Confidence falls 6 → 3 → 1.5 questions’ worth and the status becomes rusty, not weak. Strategy blends it with a fallback (the student’s accuracy on similar questions, 0.55): (1.5 × 0.72 + 2 × 0.55) ÷ 3.5 ≈ 0.62. After the test, new results count max(30%, 1 ÷ (confidence + 1)) = 40%, so the estimate catches up in one test. A never-tested chapter uses the fallback alone.

Earlier tests are never deleted: cards and summaries stay in storage, and the profile can be rebuilt from them if a rule changes.

## Prompts and token budgets

Every prompt has a fixed budget that does not grow with a student’s history, because history lives in the profile and in storage, never in the prompt.

| AI call | When | Input | Tokens in / out | Stored as |
| --- | --- | --- | --- | --- |
| Question ruling (S4) | after the test, per triaged question | photos + question + reference + approaches + rule labels | \~3,000 / \~330 | question\_ruling |
| Test insight | after analysis, per student | test summary + 12–15 flagged question lines | \~1,100 / \~400 | test\_insight |
| Pre-exam strategy | 24 h before a test, per student | trends + last 5 insights + profile + candidate plans | \~1,000 / \~300 | strategy\_plan |

Why not dump all questions into one prompt: an LLM miscounts aggregates such as accuracy by hour, its attention goes to unremarkable questions, and five tests of dumps would be about 9k tokens and growing. Code supplies exact numbers; the AI judges.

### Pre-exam strategy

Code first assesses everything: estimated accuracy per section and chapter (rusty chapters blended toward the fallback), every section order scored (3 sections give 6 orders), time boxes, thresholds and the profile rows marked open or recurring. Then the AI decides from about 1k tokens:

```
TEST     GT4 · 180 min · Physics/Chemistry/Maths, 30 each · +4/−1
PORTION  Physics: Ch5 (8 q), Ch8 Rotational motion (6 q, RUSTY, est. 0.62)

CANDIDATE PLANS (scored by code)
 A  Chem → Phys → Maths | 45 / 65 / 70 min | expected 182
 B  Phys → Chem → Maths | 65 / 45 / 70 min | expected 178

TRENDS (last 5 tests, oldest → newest)
 Maths marks/min        0.60 0.65 0.70 0.68 0.70
 accuracy in hour 3     48%  45%  44%  43%  41%
 time vs class median   1.5x 1.4x 1.4x 1.5x 1.4x
 easy questions skipped  4    5    7    6    6
 net answer changes     −1    0   −2   −1   −1
 calculation-slip share 20%  24%  28%  27%  30%

LAST 5 TEST INSIGHTS (top issues)
 GT3: hour-3 numericals collapse; right→wrong changes; slow methods
 GT2: calculation slips in kinematics; skipped easy Chemistry

RULES  pick A or B or adjust times (total 180); max 3 habits;
       use only numbers above; return JSON
```

The answer (stored as strategy\_plan) for att\_8812: Chemistry first (45 min), then Physics (65 min), Maths capped at 60 min, 10 min review; move on after about 3 minutes in the first pass; rotational-motion questions in the second pass; answer only after ruling out 2 options; a 30-second arithmetic recheck on numericals; keep the first answer unless the recheck finds an error.

### Rules the strategy engine applies

| Profile signal | Strategy rule |
| --- | --- |
| marks per minute differ by section | start with the most marks per minute; time-box the slowest |
| fatigue seen in 3 of the last 5 tests | the section needing most focus goes before the fatigue minute |
| easy questions skipped | two passes: first answer anything solvable within 1.5× the median |
| right→wrong changes, net negative | change an answer only after finding a specific error |
| time sinks | hard stop at 2.5× the class median, then mark for review |
| negative marking +4/−1 | answer only if P(correct) > 1 ÷ (4 + 1) = 20%; higher for students whose guesses are usually wrong |
| written answers fade late | if a paper has both, written answers first |

A rule fires only with enough evidence; no personal rule comes from a single test. Code checks the AI’s plan: times must add up to the duration and every number must come from the prompt. If a check fails, the best candidate plan is used instead.

## Rules reference: analysis (S1–S6)

Every rule here is plain code with fixed thresholds, so the same inputs always give the same labels. Thresholds are starting values to tune on real data.

### S1 Question facts (per student per question)

| Field | Rule |
| --- | --- |
| visit | from question\_entered to the next question\_left; time between app\_backgrounded and app\_foregrounded is cut out; all times use mono\_ms |
| time\_on\_q | sum of all visits |
| visits\_n | number of visits |
| first\_answer\_s | time from first entry to the first answer\_set |
| answer path | the distinct answers in order; each change labelled wrong→right, right→wrong or wrong→wrong against the key |
| outcome | correct / wrong (host record wins) · skipped = seen, no answer · not reached = never entered |
| position, minute | order of first entry; minute into the exam of the final answer |
| review | marked for review, and whether it was revisited afterwards |

### S2 Class stats (per question, timed tests with complete telemetry only)

| Stat | Rule |
| --- | --- |
| correct\_rate | correct ÷ answered |
| median\_time\_correct | median time\_on\_q of correct solvers; also the 25th and 75th percentile |
| small classes | under 30 correct solvers, blend with the concept’s median: (n × own + 30 × concept) ÷ (n + 30) |
| difficulty | easy if correct\_rate ≥ 70% · medium 40–70% · hard < 40% |

### S3 Triage (per student)

Speed ratio r = time\_on\_q ÷ median\_time\_correct.

| Label sent to the AI | Rule |
| --- | --- |
| speed band | fast r < 0.7 · normal 0.7–1.5 · slow 1.5–2.5 · very slow > 2.5 |
| decisiveness | decisive: 1 visit, no change · revisited: 2+ visits, no change · changed: with its direction · marked for review |
| guess flag | answered in under 0.2 × the median |

A question’s photos are read when it is wrong, r ≥ 1.5, or the answer changed. Up to 15 per student, in that priority. Each question also gets up to 25 fast correct solvers (r ≤ 0.7) read across the class, so fast approaches are found. A photo that fails the blur or blank check is not sent.

### S5 Approach timing (per question)

- Group the rulings’ approach labels per question (embedding match to the catalogue, else a new approach).
- Per approach: number of correct solvers and their median time.
- An approach’s time is used only when at least 10 correct solvers used it.

### S6 Diagnosis: first matching row wins

| # | Condition | Diagnosis |
| --- | --- | --- |
| 1 | never entered | not reached |
| 2 | skipped, question easy | skipped easy one |
| 3 | skipped, question medium or hard | skipped wisely |
| 4 | wrong, r < 0.2, no work on the page | likely guess |
| 5 | wrong, work reaches the key’s answer, a different option marked | marking slip |
| 6 | wrong, error type calculation (arithmetic, signs, algebra, copying, units) | careless slip |
| 7 | wrong, error type concept or formula | concept gap |
| 8 | wrong, r > 2.5, no clearer cause | time sink |
| 9 | correct, r < 0.2, no work | lucky guess suspect |
| 10 | correct, r ≥ 1.5, approach median ≥ 2× the teacher method’s | correct but slow method |
| 11 | correct, r ≥ 1.5, revisited or changed | correct but hesitant |
| 12 | correct, r < 1.5 | mastered |

**Guardrails on the AI ruling.** The AI’s diagnosis is accepted only if it is in the allowed set for the outcome (correct: mastered, slow method, hesitant, lucky guess; wrong: concept gap, careless slip, marking slip, likely guess, time sink; skipped: skipped easy, skipped wisely). “Rushed” needs r < 0.7 and “stuck” needs r ≥ 1.5. Confidence must be at least 0.7. Otherwise the table above decides.

**Minutes saveable** = time\_on\_q − the teacher method’s median, only for “correct but slow method” and only when that median comes from 10 or more solvers.

## Rules reference: memory and strategy

The summariser, profile updater and strategy engine are plain code. A rule needs a minimum amount of evidence before it fires, so one odd test never becomes a personal rule.

### Test summary: how each part is computed

| Part | Rule |
| --- | --- |
| section accuracy | correct ÷ attempted in that section |
| marks per minute | net marks (with negative marking) ÷ minutes spent in the section |
| format speed | median speed ratio r over that format’s questions |
| negative marks | wrong answers × the penalty |
| concept | attempts, correct, most common diagnosis |
| skill issue rate | slips ÷ questions with readable work where the check was not “not seen” |
| navigation style | linear if 80%+ of first visits follow paper order · skip-and-return if 10%+ of questions are skipped and come back · section hopping if 6+ section switches |
| accuracy and pace by hour | answers grouped by the minute they were given, in 60-minute bins |
| review follow-through | revisited ÷ marked for review |

### Findings (each fires only above its threshold)

| Finding | Fires when |
| --- | --- |
| time sinks | minutes over 2.5× the median, summed over very-slow questions, ≥ 10 |
| harmful changes | 2+ right→wrong changes, or more right→wrong than wrong→right |
| fatigue | last-hour accuracy at least 15 points below first-hour, with 10+ answers in each hour |
| easy skips | 3+ skipped questions the class found easy |
| calculation slips | careless slips are 25%+ of wrong answers and at least 4 |
| slow methods | 2+ “correct but slow method” questions |
| slow section | a section’s marks per minute below 0.6× the best section’s |
| guessing | 4+ likely guesses, or 8+ marks lost to negative marking |

### Profile updates

- **Measured every test** (section, format, skill, behaviour): new = 0.7 × old + 0.3 × this test, only when this test has 5+ questions for it.
- **Concept mastery,** per question on that concept: new = (1 − α) × old + α × score, with α = max(0.3, 1 ÷ (confidence + 1)); confidence then rises by 1.

| Diagnosis | Score |
| --- | --- |
| mastered | 1.0 |
| correct but hesitant | 0.8 |
| correct but slow method | 0.7 |
| marking slip | 0.6 |
| careless slip | 0.5 |
| lucky guess suspect | 0.3 |
| likely guess, time sink | 0.1 |
| concept gap | 0 |
| skipped, not reached | no update |

- **Fading:** before any read, confidence × 0.5^(days since last seen ÷ 60).
- **Status:** unknown = never seen · rusty = last seen 90+ days ago and confidence < 2 · weak = mastery < 0.4 with confidence ≥ 3 · strong = mastery ≥ 0.75 with confidence ≥ 3 · otherwise ok.
- **Trend:** up or down when the last 3 updates moved mastery by more than 0.05 in one direction.
- **Fatigue minute:** the median, over the last 5 tests, of the first hour where accuracy fell 15+ points.

### Repair tracking inside the profile rows

| Step | Rule |
| --- | --- |
| key | each Layer 2 finding carries (type, target), for example (section\_overrun, Maths); it updates the profile row with the same key, with no separate card table |
| target | each finding type has a fixed, measurable target checked by code, for example section time ≤ class median × 1.1, or 0 concept errors on that concept |
| not tested | the concept or section is absent from this test → no change |
| status | new → open (seen in a 2nd test) → improving (target met once) → resolved (met 2 tests in a row) → recurring (missed again after resolved) |
| action followed | each action\_id has a code check (for example “started with Chemistry?”); stored as yes or no and shown in the next feedback and strategy |
| size | lives on existing profile rows, so the profile stays fixed-size |

### Strategy rules (code scores, AI decides)

| Rule | Needs this evidence | Produces |
| --- | --- | --- |
| section order | marks per minute from 3+ tests | every order scored with accuracy cut after the fatigue minute; best 2 sent as candidate plans |
| time boxes | the same | minutes split by expected marks gained; slowest section capped; 10% kept for review |
| first pass | time sinks or easy skips open | move on at 1.5× the class median |
| hard stop | time-sinks trait recurring | stop at 2.5× the median, mark for review |
| answer only if | negative marking in the test | P(correct) > penalty ÷ (reward + penalty), e.g. 20% at +4/−1; higher if the student’s guesses are usually wrong |
| rusty chapters | status rusty or unknown | estimate blended with the fallback; questions moved to the second pass |
| keep first answer | harmful changes in 2 of the last 5 tests | change only after finding a specific error |
| arithmetic recheck | calculation-slips skill open | 30-second recheck on numericals |
| written first | written answers fade late, in 3 of the last 5 tests | written section before MCQs |

## Scaling and operations

Work is split into small jobs on queues; stateless workers pull them and autoscale on queue depth. Nothing is assigned by hand and nothing is scaled by hand at run time.

### Compute: the existing Kubernetes cluster

| Part | Choice |
| --- | --- |
| Compute | the existing Kubernetes cluster (given as an assumption) |
| Orchestration and barriers | Argo Workflows: one workflow run per test; S2, S5 and the end of S4 wait for all bundles |
| Job workers (work known up front) | Indexed Jobs started by Argo: bundles of 100 students, `parallelism` = concurrency cap |
| Queue workers (work that arrives) | Deployments on SQS queues (chunk, photo, prompt, insight, strategy), scaled by KEDA from 0 up to a maximum |
| Nodes | a fixed node pool, or Karpenter / Cluster Autoscaler adds nodes for Pending pods |
| Managed services kept | S3, SQS, Postgres (+ PgBouncer), Redis, Bedrock |

KEDA (about 3 pods) and Argo (about 2 pods) are add-ons that run as normal pods on the cluster’s nodes, one install each for the whole cluster. KEDA only sets pod counts for queue workers; Argo only decides what runs next for job workers. On-prem, SQS becomes RabbitMQ, S3 becomes MinIO and Postgres runs with Patroni; the workers stay the same.

### Who takes which job

1. **Job steps** (S1, S2, S3, S5, S6, Layer 2 summary, Layer 3, strategy planner): Argo cuts the test’s attempt list into bundles of 100 and starts an Indexed Job. Each pod’s index is its bundle: one bulk read, the work in memory, one bulk upsert, exit.
2. A crashed bundle is retried alone. Writes are upserts keyed by (attempt, question) or (attempt, stage), so running one twice gives the same result.
3. **Queue steps** (event writer, photo intake, and in Case B the AI, insight and strategy workers): one SQS message per unit of work, IDs only. Whichever pod is free takes the next message; while it works, the message is hidden from others (visibility timeout). On success the pod writes to Postgres and deletes the message.
4. If a pod crashes, the message reappears and another pod retries it. After 5 failures it moves to a dead-letter queue for inspection.
5. S2 and S5 need every student first: Argo starts them only after the previous Job reports all bundles complete. In Case B, Argo waits until the prompt queue is empty and the ruling count equals the triage count.

### Autoscaling is automatic

- Each queue worker type is scaled by KEDA on its queue’s backlog per worker (for example 100 messages per worker), from 0 or 1 up to a maximum.
- The maximum comes from what sits downstream: the Bedrock tokens-per-minute quota (enforced by a shared token-bucket rate limiter in Redis) and Postgres connections (RDS Proxy or PgBouncer).
- Queue workers scale back to zero when their queue is empty; job workers exit when their bundles are done, and Argo’s parallelism setting caps how many run at once.
- The only manual steps are one-time: requesting higher Bedrock quotas and setting the maximums.

### Bedrock: batch and on-demand

- **Photo rulings run as batch inference.** A batch dispatcher builds JSONL files within the size limits (about 20,000 requests per 5 GB job with images embedded), submits up to the concurrent-job limit, watches job state, writes results back and enqueues S5. 5,000 students give about 100,000 requests, so 5 jobs running at once.
- **Test insights and strategies run on-demand** through the rate limiter, with exponential backoff on throttling and cross-region inference for headroom. Time = total tokens ÷ the account’s tokens-per-minute quota; 7.5M tokens at 2M per minute is about 4 minutes.
- **Prompt caching** covers the fixed instruction text at the start of each call.

### Model hosting when exams are bursty

Bedrock on-demand and batch are billed per token, so a model that sits unused between exams costs nothing. Idle cost only appears with options that reserve capacity by the hour.

| Option | Cost while idle | Exam-day burst | Operations | Fit |
| --- | --- | --- | --- | --- |
| Bedrock on-demand + batch (chosen) | none, pay per token | limited by account quotas; raise them once | none | best for bursty exams |
| Bedrock Provisioned Throughput | paid per hour even when unused | guaranteed capacity | low | only for steady, heavy daily load |
| Claude API directly, or Google Vertex AI | none, pay per token | own quotas; a second provider as fallback | low | backup if Bedrock quotas run short; check data residency |
| SageMaker asynchronous endpoint with an open vision model, scaling to zero | near zero | cold start of minutes, GPU billed per hour while running | medium | only if quality on real rough work matches Haiku |
| AWS Batch or EC2 Spot GPUs started per exam, open model | none | must start and load the model each time; Spot can be interrupted | high | very large, steady volume only |

The choice stays Bedrock on-demand + batch: no idle cost, no servers, and the 50% batch price for the photo rulings. A second per-token provider is the cheap insurance against quota limits on a big exam day.

### Postgres and SQS together

Postgres is the system of record (what exists and its state); SQS is the to-do list (what to do next). Postgres could serve as a queue at 5,000 students with SELECT … FOR UPDATE SKIP LOCKED, but SQS gives visibility timeouts, dead-letter queues and the backlog metric that autoscaling needs. A transactional outbox keeps the two consistent: a stage writes its state and an outbox row in one transaction, and a relay publishes the outbox to SQS.

### Sizing for one 5,000-student test

| Component | Size | Count |
| --- | --- | --- |
| Facts, triage, card and summary workers | 1 vCPU / 2 GB | 4 → 16, autoscaled |
| Photo check workers (download + OpenCV) | 1 vCPU / 2 GB, about 20 downloads at a time | 8 → 16 |
| Event writer | 1 vCPU / 2 GB | 2 → 8 |
| Batch dispatcher | 0.5 vCPU / 1 GB | 1 |
| On-demand AI workers (insights, strategy) | 0.5 vCPU / 1 GB, about 16 calls in flight each | 2 → 8 |
| Upload-link API | 0.5 vCPU / 1 GB | 2 |
| Postgres | 4 vCPU / 32 GB (db.r6g.xlarge), question facts partitioned by month | 1 primary + 1 read replica |
| Redis | small node, about 1.5 GB | 1 |

### Caching AI output

- Every AI output is a Postgres row keyed by (attempt, type, input\_hash, prompt\_version).
- Students only read: opening an insight 50 times is 50 reads (Redis in front for hot rows) and zero AI calls. There is no regenerate button.
- Outputs are generated ahead of time: insights right after analysis, strategies 24 hours before the next test.
- If something is ever generated on first view, a per-key lock lets one request make the call while the others wait for the stored row.
- A new row is written only when inputs change (official key change, re-grade, new prompt version); the old row stays for audit.
- Temperature 0 keeps the wording stable; storage is what guarantees it never changes.

## Costs and timeline

A 5,000-student test costs about $72 in AI calls, about $0.014 per student, and feedback is ready the same evening. Prices are Bedrock list prices as of December 2026: Claude Haiku 5.5 $0.10 / $0.50 per million input / output tokens, Claude Sonnet 5.5 $2 / $10, batch at half price.

| AI cost per test | 5,000 students | 100,000 students |
| --- | --- | --- |
| Question rulings, Haiku 5.5 batch (20 photo questions each, \~$0.00023 per request) | \~$23 | \~$460 |
| Low-confidence retries on Sonnet 5.5 batch (\~10%, \~$0.0046 each) | \~$46 | \~$920 |
| Test insights, Haiku on-demand (\~$0.0003 each) | \~$1.50 | \~$31 |
| Pre-exam strategies, Haiku on-demand (\~$0.0003 each) | \~$1.50 | \~$30 |
| **Total** | **\~$72** | **\~$1,440** |
| With triage (about 10 photo questions per student) | \~$37 | \~$720 |

Reference transcription is once per question (about $0.006 each) and is negligible. Retries are the largest line, so the confidence threshold is the main cost lever. Assumptions: about 1.2 photos per question, photos resized to 1008×1344 px (1,728 image tokens each).

### Timeline for one 5,000-student test

1. Test closes; 15-minute grace for late chunk uploads.
2. S1 to S3 (facts, class stats, triage): about 10 minutes.
3. Photo-upload deadline: close + 2 hours.
4. S4 question rulings as 5 batch jobs: a few hours; plan for up to a day.
5. S5, S6 and test summaries: about 10 minutes.
6. Test insights: about 5 minutes on-demand.
7. Profile update: minutes. Feedback is ready the same evening, days before official results.
8. 24 hours before the next test: strategies for all 5,000 students in a few minutes.

Storage growth per 5,000-student test: about 150 MB of compressed telemetry chunks and about 18 GB of rough-work photos in S3 (5,000 × 20 questions × 1.2 photos × \~150 KB), plus 5 million event rows and 450,000 question rows in Postgres.

## Future extensions and open questions

Extensions the same data supports, out of the problem’s strict scope:

- **Practice before a test:** pick unseen questions for weak concepts and skills from the host’s bank.
- **Teacher, parent and director views:** the same profile tables rolled up per class, a weekly parent summary, at-risk flags.
- **Syllabus and coverage tracking:** separates “not taught yet” from “weak” where tests may include untaught chapters.
- **Live exam signals:** a small heartbeat on top of the chunk design, if proctoring or live dashboards are ever needed.
- **Self-hosted vision model:** only worth it at large, steady volume; exams are bursty, so GPUs would sit idle most of the month.

Open questions:

- [ ] Does the host provide step-wise reference solutions for every question, or only for some?
- [ ] What are this account’s Bedrock quotas for Haiku 5.5 and Sonnet 5.5 (tokens per minute, batch job size, concurrent jobs)?
- [ ] How long may student photos and telemetry be kept under the institution’s contract and India’s DPDP Act?
- [ ] What confidence threshold balances retry cost against ruling quality? Measure on about 100 real rough-work photos.

## Sources

- [Brillianse](https://brillianse.ai) — product modules (CMS, Learn, Assess, Support)
- [Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing) — Haiku 5.5, Sonnet 5.5, Opus 5.5, batch discount
- [Claude vision](https://platform.claude.com/docs/en/build-with-claude/vision) — image token formula (28×28 px patches) and resolution limits
- [Amazon Bedrock pricing](https://aws.amazon.com/bedrock/pricing/) — batch at 50% off, DeepSeek v3.2 prices
- [AWS Bedrock pricing summary](https://www.getapipulse.com/blog-aws-bedrock-pricing.html) — Claude 5.5 global and in-region prices on Bedrock
- [Bedrock batch inference data](https://docs.aws.amazon.com/en_us/bedrock/latest/userguide/batch-inference-data.html) — batch quota types
- [Bedrock batch inference announcement](https://aws.amazon.com/blogs/machine-learning/enhance-call-center-efficiency-using-batch-inference-for-transcript-summarization-with-amazon-bedrock) — example batch limits (records, file and job size, concurrent jobs)
- [Amazon Textract pricing](https://aws.amazon.com/textract/pricing/) — Detect Document Text per-page price
- [Mathpix API pricing](https://mathpix.com/pricing/api) — math OCR per-image price
