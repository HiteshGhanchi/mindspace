# Architecture and how the prototype maps to production

## Data flow

```mermaid
flowchart LR
  subgraph device["Student device (during the exam)"]
    D[event log in SQLite] -->|every 5 min, gzip chunk| U[(pre-signed PUT)]
  end
  API[upload-link API] -.->|pre-signed URL| D
  U --> S3[(S3 / MinIO telemetry)]
  S3 -->|object created| CQ[[chunk queue]]
  CQ --> EW[event writer: queue worker]
  EW -->|one transaction, idempotent| PG[(Postgres)]
  PH[photos after the exam] -->|one call for all links| PS3[(S3 / MinIO photos)]
  PS3 --> PQ[[photo queue]] --> PI[photo intake: pHash, blur, blank] --> PG

  PG --> S1[S1 facts] --> S2{{S2 class stats: barrier}} --> S3t[S3 triage]
  S3t --> S4[S4 AI ruling #1: photo + facts] --> S5{{S5 approach timing: barrier}} --> S6[S6 question cards]
  S6 --> L2[Layer 2 summary: code] --> INS[AI insight #2: ~1.2k tokens, code-verified]
  INS --> L3[Layer 3 profile: fixed size, code]
  L3 --> PL[planner: 72 plans, top 3] --> STR[AI strategy #3 + validator]
  PG --> UI[read-only UI + JSON API]
```

* **Double-diamond boxes are barriers**: S2 needs every S1 bundle, S5 needs every S4 bundle.
* AI is used three times (rulings, insight, strategy). Everything that produces a number a student sees (time, correctness,
  minutes saveable, medians, statuses, plan score) is code. The AI reads photos, writes prose and picks among candidates;
  code verifies what it says.
* Each AI call sees a bounded, structured input and never raw events, past photos or transcripts.

## Prototype to production

| Prototype | Production | Notes |
|---|---|---|
| `mindmap/ingestion/device.py` (SQLite log, 5-minute chunks) | mobile/web client SDK | Outbox survives offline; chunks are sealed on `mono_ms`, not wall-clock. |
| `upload_api.py` (FastAPI) | API Gateway + Lambda (or a small service) | Only synchronous call on the exam path; hands out pre-signed URLs, so devices hold no credentials. |
| MinIO | **S3** | Key `t{tenant}/{test}/{attempt}/{from}-{to}.json.gz`. |
| `notifier.py` (polls the bucket) | **S3 ObjectCreated -> SQS** | MinIO cannot publish to SQS; the polling shim re-emits on a re-written key like S3 does, so the writer is idempotent by design. |
| ElasticMQ (`chunk-queue`, `photo-queue`, dead-letter queues) | **SQS** | `maxReceiveCount` 3 then DLQ. |
| `event_writer.py` loop, `photo_intake.py` loop ("queue worker") | **KEDA-scaled deployment** pulling from SQS | Scale on queue depth; stateless; idempotent on `(attempt, chunk_no)` and `event_id`. |
| `orchestrator/run.py` (stage runner) | **Argo Workflow** | `STAGES` in `stages.py` is the workflow definition: ordered, each stage lists the stage it waits for. |
| `orchestrator/bundles.py` + stage `run_bundle(test, attempt_ids)` ("job worker") | **Argo Indexed Jobs**, one pod per bundle of 100 | Bundles are independent; `stage_run` plays workflow status so a failed bundle re-runs alone. |
| `AI_MODE=live` (Redis token bucket, one call at a time) | **Case B: on-demand** | Shared rate limit across all workers (atomic Lua script). Use for small cohorts and the strategy call. |
| `AI_MODE=batch` (JSONL, Message Batches, poll, read by `custom_id`) | **Case A: batch** | 50% price; 5,000 students x ~14 calls. Results can arrive in any order, so matched by `custom_id`. |
| `AI_MODE=recorded` (fixtures) | CI, demos, regression tests | Deterministic and offline. |
| Postgres 16 (single instance) | RDS/Aurora Postgres | Partition `attempt_event` by test/month; archive raw events after analysis. |
| Redis | ElastiCache | Rate limiter and per-key cache locks. |

## Design decisions worth knowing

* **Idempotency everywhere.** Chunks, events, photos, stages (bundle rows) and AI calls (cache key) can all be replayed safely.
* **Offline-first telemetry.** Durations come from the device monotonic clock; chunks may arrive late and out of order and nothing is lost (`make ingest-demo`).
* **Guardrails around the model.** `approach_id` must be in the question's list; low confidence or contradicting the logged facts means the AI part is ignored; every insight number and reference is re-checked; strategy plans are validated against the chosen candidate with a template fallback.
* **Prompts are written from tables with caps.** Builders drop the lowest-priority lines until the prompt fits the token budget, so the cap holds by construction.
* **Fixed-size profile.** Row counts are bounded by closed vocabularies (30 concepts, 5 skills, 3 sections, 6 traits), not by the number of tests.
