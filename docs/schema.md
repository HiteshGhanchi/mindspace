# Data and memory schema

32 tables in Postgres 16, created by `db/migrations/001..014_*.sql` (all idempotent: `make migrate`).
Questions and approaches are keyed `(test_id, id)` so the literal ids `Q14` and `Q14_A1` repeat in every test.

## The memory layers

| Layer | What it is | Size | Written by | Read by |
|---|---|---|---|---|
| Raw | events, chunks, photos | grows with every test | ingestion | S1 only. **Never any prompt.** |
| 1: question card | one record per question per attempt: facts + diagnosis + minutes saveable | 30 per attempt | S1-S6 (code; AI call #1 is an input) | Layer 2 |
| 2: test summary + insight | totals, sections, concepts, diagnosis counts, >= 5 time sinks; then a verified headline, findings, <= 3 actions | 1 record per test | code; AI call #2 | Layer 3, the strategy prompt (last headlines only) |
| 3: profile | concept, skill, section and behaviour-trait state with repair fields | **fixed: 44 rows per student** | code only | strategy planner and prompt, UI |

Compression happens at each step: ~100 raw events -> 30 cards -> ~1.2k tokens of summary lines -> a fixed profile.
A prompt only ever sees one layer step up from the data it needs.

## Reference
| Table | One line |
|---|---|
| `tenant` | An academy; every chunk key starts with `t{tenant}/`. |
| `student` | Persona students (`persona` set) and the 200 background class students (`is_background`) used only for class medians. |
| `test` | GT1, GT2, HW1, GT3 (taken) and GT4 (upcoming); `seq` is the order profiles are updated in. |
| `question` | Section, type, answer key, concept, difficulty, stem. 30 per Grand Test, 10 for the homework. |
| `approach` | Four fixed ids per question (`_A1` specified with 3 reference steps, `_A2`, `_A3`, `_OTHER`). |

## Ingestion
| Table | One line |
|---|---|
| `attempt` | One student taking one test; status in_progress -> submitted -> analysed. |
| `telemetry_chunk` | One uploaded gzip chunk. Primary key `(attempt_id, chunk_no)` is the chunk idempotency key. |
| `attempt_event` | One raw device event. `event_id` is the primary key, `(attempt_id, seq_no)` unique: the event idempotency keys. |
| `rough_work_ref` | One photo: status (accepted/duplicate/rejected), pHash, blur score, quality, real vs placeholder. Max 4 per question. |

## Analysis (Layer 1)
| Table | One line |
|---|---|
| `question_fact` | S1: time, visits, navigation order, final answer, correct/wrong/skipped, answer changes and direction. |
| `class_stat` | S2: % correct and median time of correct solvers per question (background class only). |
| `triage` | S3: time ratio, speed bucket, labels (wrong, slow_correct, right_to_wrong, long_skip), has_photo, selected for AI. |
| `ai_ruling` | S4: validated AI reading of the rough work: approach_id (from the list), error type and step, 12 checks, confidence, model. |
| `class_approach` | Which approach each class student used (prototype: simulator truth; production: batch AI rulings on class photos). |
| `approach_timing` | S5: median time per approach per question, only with >= 10 correct solvers. |
| `question_card` | S6: diagnosis, approach, `minutes_saveable` (code), whether the AI part was used, the compact card shown to the student. |

## Memory (Layers 2 and 3)
| Table | One line |
|---|---|
| `test_summary` | Layer 2 (code): totals, per-section, per-concept, diagnosis counts, time sinks, behaviour facts, wrong items. |
| `test_insight` | Layer 2 (AI call #2): headline <= 20 words, findings, <= 3 actions, the 9 code checks, the prompt and its token count. |
| `concept_state` | Layer 3: 30 rows per student: blended mastery, confidence, `times_seen`, `met_streak`, `status`, `last_action`, `action_followed`. |
| `skill_state` | Layer 3: 5 skills (sign care, method selection, calculation accuracy, answer review, time management), same repair fields. |
| `section_profile` | Layer 3: 3 rows per student: blended accuracy, speed ratio vs class, confidence. |
| `behaviour_trait` | Layer 3: 6 code-defined traits with detection rules, same repair fields. |
| `profile_snapshot` | The profile after each test (bounded JSON): feeds the timeline UI, the 5-test trends and "fix not tried" history. |
| `strategy_plan` | Pre-exam plan: 3 candidates, chosen plan, why, the exact prompt and tokens, validation, `followed` after the test. |

## AI and operations
| Table | One line |
|---|---|
| `ai_cache` | Every AI output keyed by `(subject, prompt_type, input_hash, prompt_version)`; a re-run is all hits. |
| `token_ledger` | One row per model call and per cache hit: prompt type, provider (claude or recorded), model, mode, input/output tokens, cost. |
| `analysis_progress` | Per-attempt stage status shown on the progress page (plays a Step Functions execution view) for the web reviewer's own attempt. |
| `kv_seen` | Cloud mode only: which S3 objects the notifier already announced (Redis hash locally). |
| `ai_lock` | Cloud mode only: per-key lock with expiry so two workers never pay for the same AI call (Redis SET NX locally). |
| `rate_bucket` | Cloud mode only: token bucket for live AI calls (Redis Lua script locally). |
| `usage_limit` | Per-visitor (hashed IP) daily counters for analysis runs and strategy generations. |
| `stage_run` | Orchestrator bookkeeping (plays Argo workflow status): one row per bundle per stage; makes runs resumable. |

## Repair fields and statuses (Layer 3)
Every concept, skill and trait row carries the same repair fields:

* `times_seen`: tests in which the problem was present. `met_streak`: consecutive clean tests since.
* `status`: `new` (no problem recorded) -> `open` (first problem) -> `recurring` (again, or after a fix) or `improving` (clean) -> `resolved` (clean twice in a row).
* `last_action`, `action_followed`, `last_action_seq`: the insight action given for this row and whether the next test that can show it did (`practice_method` -> the specified approach was used; `recheck_signs` -> the ruling's sign-care check; behaviour actions -> the behaviour is absent).

Update rule per test: confidence decays by half every 60 days, then `alpha = max(0.3, 1/(confidence+1))`,
`value = alpha * observation + (1 - alpha) * value`, `confidence += 1` (cap 8). All thresholds are in `config/rules.yaml`.
