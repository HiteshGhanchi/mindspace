# Token budget

All numbers below are produced by `make tokens` (ledger report) and stored in `docs/token_proof.json`.
In `AI_MODE=recorded` token counts come from a deterministic offline estimator; `live` and `batch` log the API's real usage.
Prices (Dec 2026, per million tokens): Haiku 5.5 $0.10 in / $0.50 out, Sonnet 5.5 $2 / $10, Message Batches 50% off.

## What goes into each prompt

| Call | Model | Contents | Never contains |
|---|---|---|---|
| #1 ruling (per triaged question) | Haiku 5.5, retry Sonnet 5.5 | Fixed instructions (~550 tok); one question with its stem, answer key, the student's final answer, the 4 approaches with ids and reference steps, triage flags; the question's own photo(s), downscaled to 1,024 px (~970 image tokens) | events, other questions, other photos, history |
| #2 insight (per test) | Haiku, retry Sonnet | Instructions (~560) + Layer 2 summary lines with ids (sections, <= 10 time sinks, <= 4 wrong answers, behaviour) + the previous headline | events, photos, rulings, older tests |
| #3 strategy (per upcoming test) | Haiku, retry Sonnet | Instructions (~500) + test layout, <= 5 trend lines, behaviour block, <= 5 active problems "(seen/tests, fix not tried)", <= 5 weak concepts mapped to the test's questions, <= 5 headlines, 3 candidate plans | events, photos, rulings, past prompts |

Insight and strategy prompts are held under **1,500 tokens** by construction (the builder drops lowest-priority lines until they fit)
and by tests (`make guards`).

## Average per call (ledger)

| Call | Avg input | Avg output | Calls per student per test | Sonnet retry rate* |
|---|---|---|---|---|
| ruling | 1,159 | 243 | 13.5** | 1.9% |
| insight | 1,096 | 500 | 1 | 8.3% |
| strategy | 1,418 | 255 | 1 (per upcoming test) | 33%* |

\* From a handful of calls; the retries are mostly the guardrail cases the seed data deliberately contains. Treat as illustrative.
\*\* Taken from the three heavy persona students (about half of questions have rough-work photos). A real cohort will have fewer.

## Cost of one 5,000-student test (~22k tokens per student)

| Mode | Cost |
|---|---|
| Case A: Message Batches | **about $18.56** |
| Case B: live | about $37.04 |

## Tokens vs tests taken (s_1042)

![tokens vs tests](token_chart.png)

| Tests taken | Naive dump | Mindmap insight prompt |
|---|---|---|
| 1 | 20,846 | 1,216 |
| 4 | 69,674 | 1,304 |
| 7 | 128,639 | 1,302 |
| 10 | 188,709 | 1,093 |

"Naive" is every raw event of every test so far plus every past ruling (photos excluded, so a real naive system is larger).
Summed over 10 tests: 1,013,825 tokens naive vs 12,441 (81x). Tests 1-4 are the real pipeline; 5-10 simulate the same persona
and run the same pure code in memory (the in-memory path reproduces the stored prompts of tests 1-4 within 5 tokens).
The strategy prompt (1,407 tokens for s_1042) reads the fixed-size profile, so it does not grow with tests either.

## How the saving is achieved

1. **Code does the arithmetic.** Time, correctness, medians, saveable minutes and statuses never go through a model.
2. **One question at a time.** The ruling call sees one question and its photo, not the paper.
3. **Compress, then reason.** Events -> question cards -> ~1.2k tokens of summary lines -> fixed-size profile.
4. **Structured memory instead of transcripts.** The profile keeps statuses and counters; "fix not tried" is a count, not a conversation.
5. **Cache.** Every output is stored by `(subject, type, input_hash, prompt_version)`; a re-run makes zero calls.
6. **Retry only on failure.** Sonnet is used only when Haiku's reply is invalid or unsure.
