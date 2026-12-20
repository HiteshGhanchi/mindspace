# Demo: take the test and watch the telemetry

This page is for whoever runs the exam app. It lists every telemetry event the app records, what triggers it,
and how to check that each one really arrives in the database.

## Run it (local)

```bash
make install && make up      # once: venv, Postgres, Redis, MinIO, ElasticMQ, schema
make seed                    # once: seed data (not needed for the exam itself)
make web-install             # once: npm install in web/
make api                     # terminal 1: API on http://127.0.0.1:8000 (also moves uploaded chunks into Postgres every 2 s)
make web                     # terminal 2: exam app on http://127.0.0.1:5173
```

Open http://127.0.0.1:5173, click **Start the test**. The test is `config/demo_test.yaml`: 5 minutes, 6 questions
(2 Physics, 2 Maths, 2 Chemistry). Chunks upload every `chunk_interval_s` seconds (60 here, 300 in production) and at submit.

## The live telemetry panel (open by default, bottom of the page)

| Tab | Shows |
|---|---|
| **On device** | Every event the moment it happens, newest first: sequence number, time, type, question, `mono_ms`, payload. A counter shows events not uploaded yet and a countdown to the next upload. |
| **Uploads** | One line per chunk: `chunk 000001–000014 (14 events, reconnect) → S3 ✓ 0.6 KB, key t001/DM1/att_…/1-14.json.gz`. Failures show as "retrying" or "offline, will retry". |
| **Server** | Polled every 3 s from the API: how many events Postgres holds for this attempt, which chunks arrived, and the stored rows. When the totals match the badge says `device N · server N`. |

Path being shown: **browser → (pre-signed URL) → S3/MinIO → queue → event writer → Postgres**.

## Every event type

All events carry: `event_id`, `attempt_id`, `seq_no` (1, 2, 3, ... no gaps), `client_ts` (phone clock, ISO), `mono_ms`
(milliseconds since the attempt started on a monotonic timer that cannot jump), `type`, `question_id` (null for whole-test events), `payload`.

| # | `type` | Fired when | `question_id` | `payload` | How to trigger it |
|---|---|---|---|---|---|
| 1 | `attempt_started` | the exam screen opens | null | `{device, ua}` | click Start the test |
| 2 | `attempt_submitted` | Submit is confirmed, or the timer reaches 00:00 | null | `{answered, auto}` | Submit test (or wait 5 min) |
| 3 | `question_entered` | a question is shown (first one, palette, tabs, Next/Previous) | the question | `{}` | click any question number |
| 4 | `question_left` | you move away from a question, and once more at submit | the question | `{}` | go to another question |
| 5 | `answer_set` | an option is picked or a numeric answer is entered; changing an answer adds `prev` | the question | `{value}` or `{value, prev}` | pick A, then pick B |
| 6 | `answer_cleared` | Clear answer on an answered question | the question | `{}` | Clear answer |
| 7 | `marked_for_review` | Mark for review | the question | `{}` | Mark for review |
| 8 | `unmarked` | Unmark review | the question | `{}` | click it again |
| 9 | `app_backgrounded` | the tab or app is hidden | current question | `{}` | switch tab, lock phone |
| 10 | `app_foregrounded` | the tab or app is visible again | current question | `{}` | come back |
| 11 | `connection_lost` | the browser goes offline | null | `{}` | DevTools > Network > Offline |
| 12 | `connection_restored` | the browser is online again (also triggers an upload) | null | `{}` | switch back online |
| 13 | `strategy_nudge_shown` | the coaching bar shows a nudge (per-question cap passed) | the question | planned (not built yet) | needs a strategy plan |
| 14 | `strategy_nudge_followed` | the student acts on the nudge (marks and moves on) | the question | planned (not built yet) | needs a strategy plan |

Events 1 to 12 are live now. 13 and 14 are accepted by the server and the database already, but the coaching bar that
emits them comes with the next-exam milestone.

### A quick script that touches most of them
Start, pick **B** on Q1, **Mark for review**, **Next**, type `50` on Q2, click **Maths**, pick **A** then **B** on Q3,
**Clear answer**, go offline then online in DevTools, switch to another tab and back, **Submit**.
You should see 18 events, in two chunks (one at reconnect, one at submit), and `device 18 · server 18`.

## Check it yourself

In the browser console (the app exposes its state):

```js
__mindmap.tel.events                 // every event captured on the device
__mindmap.tel.unuploaded             // events not in S3 yet
__mindmap.tel.uploads                // the chunk log
```

In the database (replace the attempt id, shown in `__mindmap.session.attempt_id`):

```bash
docker compose exec -T postgres psql -U mindmap -d mindmap -c "select seq_no, chunk_no, type, question_id, mono_ms, payload from attempt_event where attempt_id='att_new_XXXX' order by seq_no"
docker compose exec -T postgres psql -U mindmap -d mindmap -c "select chunk_no, seq_from, seq_to, n_events, s3_key from telemetry_chunk where attempt_id='att_new_XXXX'"
curl -s http://127.0.0.1:8000/api/exam/att_new_XXXX/server
```

What to verify:
1. `seq_no` runs 1..N with no gaps, and the row count equals the device count.
2. Offline: while offline events keep appearing On device; the Uploads tab says "offline, will retry"; on reconnect the chunk goes out and Server catches up. Nothing is lost.
3. Each event is written to IndexedDB before it is uploaded, so closing the tab does not lose unsent events from the device log.
4. A chunk re-sent by mistake changes nothing (the server ignores a duplicate `(attempt, chunk_no)`; see `make guards`).

## What is built and what is not yet (this slice)
Built: exam screen (section tabs, palette with answered/marked/visited colours, timer, next/previous, mark, clear, MCQ and numerical), event capture,
IndexedDB log, gzip chunk uploader with retry and backoff, 3-tab telemetry panel, mobile layout.
Not yet: rough-work photo screen, analysis progress view, feedback page, next-exam page and in-exam coaching, cloud deployment (AWS, Neon, Vercel),
access code and AI provider switch. These follow in the milestones of the deploy plan.
