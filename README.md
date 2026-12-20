# Student Mindmap

A working prototype for Brillianse.ai: **multi-modal ingestion** (exam telemetry and rough-work photos), **memory that accumulates
across tests** (a fixed-size per-student profile), and **token-efficient prompting** (no raw logs, past rough work or transcripts
in any prompt). It ingests device events and photos through queues and idempotent writers, analyses every attempt with code plus
one AI call per triaged question, writes a verified post-test insight ("Q14: substitution instead of king's property, 8.5 min
saveable"), updates a structured profile that tracks which problems recur or get resolved, and plans the next test.
Three AI calls in total, all small, all validated by code; a read-only UI shows every result, every prompt and the token ledger.

## Run it

Prerequisites: Docker with Compose, Python 3.11+. No API key needed (default `AI_MODE=recorded` replays stored responses).

```bash
make install   # .venv + dependencies
make up        # Postgres 16, Redis 7, MinIO, ElasticMQ + schema
make seed      # question bank, personas, 200-student class, telemetry, photos, recorded AI fixtures -> Postgres
make demo      # narrated end-to-end run (about 5 min the first time, seconds after), then serves the UI and opens it
make test      # pytest
```

`make demo NOUI=1` skips the server. `make ui` serves the read-only UI alone at http://127.0.0.1:8000.
`AI_MODE=live make demo` makes real calls (set `ANTHROPIC_API_KEY`; `batch` uses the Message Batches API). Live and batch have
only been exercised against stubs in tests, not the real API (no key was available while building).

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

## Architecture (full diagram: [docs/architecture-mapping.md](docs/architecture-mapping.md))

```
device log -> upload-link API -> S3 ->(event)-> chunk queue -> event writer -> Postgres      } during the exam
photos -> one call, pre-signed links -> S3 ->(event)-> photo queue -> photo intake -> Postgres } after the exam
S1 facts -> S2 class stats* -> S3 triage -> S4 AI ruling -> S5 approach timing* -> S6 cards -> L2 summary -> AI insight -> L3 profile
                                                                  (* barriers)                                  -> planner -> AI strategy
```

| Prototype piece | Production |
|---|---|
| `event_writer.py`, `photo_intake.py` (queue loops) | KEDA-scaled queue workers on SQS |
| `stage run_bundle(test, attempt_ids)` (bundles of 100) | Argo Indexed Jobs |
| `orchestrator/run.py` + `stages.py` | Argo Workflow (ordered stages, barriers) |
| MinIO / ElasticMQ / Redis | S3 / SQS / ElastiCache |
| `AI_MODE=batch` / `live` | Case A (batch, 50% price) / Case B (on-demand, rate limited) |

## Data and memory schema (details: [docs/schema.md](docs/schema.md))

Raw: `attempt`, `telemetry_chunk`, `attempt_event`, `rough_work_ref`. Reference: `tenant`, `student`, `test`, `question`, `approach`.
Layer 1: `question_fact`, `class_stat`, `triage`, `ai_ruling`, `class_approach`, `approach_timing`, `question_card`.
Layer 2: `test_summary`, `test_insight`. Layer 3 (fixed 44 rows per student): `concept_state`, `skill_state`, `section_profile`,
`behaviour_trait`, `profile_snapshot`. Strategy: `strategy_plan`. AI and ops: `ai_cache`, `token_ledger`, `stage_run`.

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
  Live and batch modes follow the Messages and Message Batches docs but were only tested with stubs.
* **No `temperature` is sent.** The brief asks for temperature 0, but Claude Sonnet 5.5 rejects the parameter and Haiku 5.5 says to omit it.
  Determinism comes from the cache and the fixtures.
* **Token counts are estimates in recorded mode** (a deterministic offline estimator); live and batch log real API usage.
* **One real photo does not match its stem.** The Q14 photo shows substitution on an integral where king's property does not
  apply; the seeded stem is a king's-property integral. A live model might flag the mismatch. See `photos/README.md`.
* **Class approach labels are simulator truth**, standing in for batch AI rulings on 200 class students' photos.
* **Profiles and insights exist for the 3 personas only** (the class is used for medians).
* **The strategy scorer is a small, documented model** (`strategy/scorer.py`). When every section fits its box, plans differ by under a mark
  and the AI breaks ties on habits. Plan-vs-actual (`strategy/follow.py`) is unit-tested and dry-run on GT3; GT4 is never taken.
* **Some "followed" judgements are proxies** (for example the sign-care check for `recheck_signs`); `drill_concept` is not observable.
* **Tokens vs tests**: tests 1-4 are the real pipeline, 5-10 simulate the same persona through the same code in memory.
* Question stems are real only for Q4, Q11, Q14, Q17 and Q19; the other 25 are placeholders with random answer keys.
* Time on a question includes time the app was in the background. MinIO's web console is absent from the frozen MinIO image used here.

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
mindmap/orchestrator  stage runner, bundles   mindmap/api + ui/  read-only UI    scripts/  demo, token chart    docs/  schema, mapping, budget
fixtures/  recorded AI replies   photos/  real and placeholder   tests/  mirrors mindmap/
```

MIT licensed.
