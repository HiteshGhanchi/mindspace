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

Open http://127.0.0.1:5173, enter the access code (`demo`; set `DEMO_CODE` in `.env`, run the API with it exported), then choose **Take a test as a new student**. The test is `config/demo_test.yaml`: 5 minutes, 6 questions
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

## The whole journey in the web app (all pages are built)

| Step | Page | What to look at |
|---|---|---|
| 1 | Access code | wrong code is refused; the code is also required by the server to start an analysis |
| 2 | Home | "Take a test as a new student" (optionally with the in-exam coaching demo) or "Explore an existing student" |
| 3 | Exam | the events above; with coaching ticked: a bar per section (time used vs the plan's box) and a nudge once a question passes the per-question cap, logged as `strategy_nudge_shown` / `strategy_nudge_followed` |
| 4 | Rough work | up to 4 photos per question; turned upright, resized to 1008x1344, blur/blank check with "Retake?", upload, then the server's intake verdict (quality ok / duplicate / rejected) |
| 5 | Progress | "Close upload window and analyse": each stage turns green with counts (for example "S3 triage: 4 questions picked for AI") |
| 6 | Feedback | section table, time sinks (click a question for its card: AI ruling, labels, photos), conceptual mistakes, insight and actions, "over time" strip with status chips and "last fix tried" |
| 7 | Next exam | section order cards, time-box bar vs what you actually spent, rules with the personal reason, watch-for tips, what changed, candidate plans, and the exact prompt with its token count and code checks |
| 8 | How it works | token ledger, the three exact prompts, tokens-vs-tests chart, cost per test |
| - | Explore students | Aarav, Diya, Kabir: feedback for GT1, GT2, HW1, GT3, profile timeline, GT4 plan |


## Coverage checklist: do each row once and you have seen everything

Run one live test as a new student (the 5-minute DM1 test), tick the coaching demo, and follow the rows in order.

| # | Feature | What to do | Where you see it |
|---|---|---|---|
| 1 | Access code | enter a wrong code, then the right one | gate page |
| 2 | All 12 telemetry events | the click-through script above (answers, change one, mark, clear, offline/online, switch tab, submit) | Live telemetry > On device |
| 3 | Chunk upload to S3 with offline retry | go offline for 10 s, then online | Uploads tab: "offline, will retry", then a chunk line with its S3 key |
| 4 | Server received the same events | wait for a chunk | Server tab: `device N · server N` |
| 5 | Duplicate chunk ignored | `python -m scripts.cloud_check` (cloud) or `make guards` | log line `duplicate_chunk`, event count unchanged |
| 6 | In-exam coaching | tick "coaching demo", stay on one question about 25 s | bar per section; the nudge; "Mark and move" logs `strategy_nudge_followed` |
| 7 | Rough-work photos | upload `photos/real/q14_kings_property.jpg` for **Q3** (it is the Q3 integral solved by king's property); add a blank or blurry shot for another question | per-photo status: uploaded / quality ok / blank: "Retake?" |
| 8 | Duplicate photo | upload the same photo a second time for Q3 | status: duplicate |
| 9 | Analysis stages | "Close upload window and analyse" | progress page: every stage turns green with counts |
| 10 | Feedback, time sinks, mistakes, over time | open "My feedback", click a question | section table, question card with labels, ruling and your photo |
| 11 | Next-exam plan | open "My next exam" | section cards, time boxes, rules with reasons, candidates, the exact prompt and token count |
| 12 | Accumulation over time | open Explore > Aarav > Profile timeline, and Kabir | traits going recurring, concepts going resolved, actions followed or not |
| 13 | Token efficiency | How it works | tokens-vs-tests chart (naive vs Mindmap), ledger, cost per test |
| 14 | Guards | `make guards` | five pytest guards pass |


## Plan vs actual (the loop after a planned test)

When a test had a plan (tick "coaching demo"), the analysis compares the plan with what you actually did, and shows it under
**My feedback > Your plan vs what you did**: section order, time boxes, per-question cap (against your longest question), and enough
time left for the final review. A part is judged against the 5-minute test's own numbers (boxes and cap are the GT4 plan scaled down).
If an earlier insight action covered that part (`timebox`, `final_review`), the matching profile row's `action followed` is set too;
actions are only judged by a LATER test than the one that gave them. The next plan then shows "Your plan for DM1: followed / not followed".

A scripted run on the deployed system (recorded AI, no Claude spend, no demo code needed; about a minute):

```bash
ENV=cloud AWS_PROFILE=mindmap python -m scripts.plan_demo
```
It takes the right section order and stays in every box, but spends 45 to 70 s on the Maths questions against a 23 s cap, so the plan
reads "not followed: per-question cap". The attempt stays in Neon under the student name "Plan demo".

## Check the live AI yourself (optional, costs a fraction of a cent)

Needs the Anthropic key in SSM (cloud) and `AI_PROVIDER=claude AI_MODE=live`. The script builds the real ruling prompt for one question,
calls Claude, validates the reply, prints real token usage against our estimate and writes the cost to the ledger, then forces the daily
budget to zero to show the switch to recorded replies.

```bash
ENV=cloud AWS_PROFILE=mindmap AI_PROVIDER=claude AI_MODE=live python -m scripts.ai_check att_9014 Q14
```

* `att_9014 Q14` (Kabir, homework): the photo is king's property on exactly the question asked, so Claude should answer `Q14_A1`, `matches_specified: true`, high confidence.
* `att_8812 Q14` (Aarav, Grand Test 1): the stored photo is substitution on a *different* integral. A live model correctly says `off_topic` with low confidence and the guardrails then ignore the AI part. The seeded demo still shows the "8.5 min saveable" story because its rulings are recorded (hand-written). To make this case work live, add a photo of the GT1 Q14 integral solved by substitution.
* Real result seen once for `att_8812 Q14`: Haiku `off_topic` at 0.1 confidence, prompt 1,763 tokens (we estimated 1,747), about $0.0003 for Haiku, $0.006 more if Sonnet is asked to retry (the pipeline no longer retries off-topic photos).
* Replies are saved under `fixtures/raw/` (git-ignored), never over the committed fixtures.
* Daily live budget: `ai.daily_budget_usd` in `config/rules.yaml` (default $0.25; env `AI_DAILY_BUDGET_USD` overrides). When used up, replies come from recorded fixtures and the UI says so.

## Honest limits of this slice
* **Everything runs on the local stand-ins** (Docker Postgres, MinIO, ElasticMQ, a thread that moves chunks and photos into Postgres every 2 s). Nothing is deployed to AWS, Neon or Vercel yet.
* **No AI provider is connected for new attempts.** The pipeline runs in recorded mode and a new attempt has no recorded replies, so for your own attempt the AI ruling stage reports "no AI reply available" (cards use facts only) and the insight and the plan are written by the code template. The seeded students show the recorded (synthesised) model replies. The Claude / Gemini provider switch is the next milestone.
* **The class baseline for the 5-minute demo test is seeded** from the Grand Test 3 numbers of questions with the same concept; the full tests use the real simulated class.
* **Photos upload with a pre-signed PUT** (the design says POST); the key, size and type checks are the same.
* **The plan-vs-actual loop** after the demo test is not wired for the in-exam sample plan yet; the nudge events are logged for it.
