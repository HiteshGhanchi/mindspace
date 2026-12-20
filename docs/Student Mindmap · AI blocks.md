# Student Mindmap · AI blocks

Dec 20, 2026 · @Hitesh

## Where AI is used

The system calls an AI model in exactly three places. Everything else (correctness, medians, triage, approach timing, summaries, profile updates, plan scoring) is code. Each AI call gets a short prompt that a code step called the **context builder** writes from stored rows using fixed templates. The AI never sees raw events or whole tables.

| # | AI block | When | Model | Calls per test (5,000 students) | Input → output |
| --- | --- | --- | --- | --- | --- |
| 1 | Question ruling (S4) | After triage, once per triaged question | Claude Haiku 5.5 (vision); Sonnet 5.5 retry when confidence < 0.7 | \~50,000 | photos + question + approach list + rule labels → `question_ruling` |
| 2 | Test insight (Layer 2) | After the test summary, once per student | Claude Haiku 5.5 (text) | 5,000 | compact test summary + last headline → `test_insight` + `test_finding` rows |
| 3 | Pre-exam strategy | Before the next test, once per student | Claude Haiku 5.5 (text) | 5,000 | test layout + trends + behaviour + weak concepts + candidate plans → `strategy_plan` |

The running example throughout is student **s\_1042**, attempt **att\_8812** in Grand Test 3 (GT3), with GT4 as the next test.

## AI 1 · Question ruling (S4)

For one triaged question, the AI reads the student’s rough-work photos and says which approach was used, whether it matches the specified approach, where the error is, and how the working looks. It runs after S1 (correctness), S2 (class medians) and S3 (triage), because the prompt carries labels that need medians.

### How the prompt is built from tables

| Prompt part | Source table | Rule | att\_8812 · Q14 |
| --- | --- | --- | --- |
| Fixed instructions | none (versioned text) | identical for every request | \~350 tokens |
| Question | `question` | text + options + answer key | Definite integral, key B |
| Approach list | `question_approach` | specified + known alternatives + OTHER, each with a fixed ID | Q14\_A1 king’s property (specified), Q14\_A2 substitution, Q14\_A3 by parts, Q14\_OTHER |
| Reference steps | `question_approach` | steps of the specified approach only | 3 steps |
| Rule labels | `question_fact`, `triage_item` | outcome, time ratio vs class median, speed bucket, visits, answer changes | correct, 4.4× (very slow), 2 visits, A→B wrong→right |
| Photos | `rough_work_ref` | status uploaded, quality ok, max 4, ordered by photo\_no | Image 1 = q14/1.jpg, Image 2 = q14/2.jpg |

Raw events, other questions and other students never go in.

### Prompt sample

```
[instructions]
You check one student's rough work for one question.
Use only the images and the facts below. Pick approach_id ONLY from the list.
Return JSON in the given schema. If the work is unreadable, say so and set low confidence.

[question] Q14: ∫₀^{π/2} sin x / (sin x + cos x) dx   options A..D   key: B
[approaches]
  Q14_A1 king's property (SPECIFIED)  steps: 1) replace x by π/2−x  2) add both forms  3) 2I = π/2
  Q14_A2 substitution
  Q14_A3 integration by parts
  Q14_OTHER anything else (describe in 10 words)
[facts] outcome: correct | time: 657 s = 4.4× class median (very slow)
        visits: 2 | answer changed A→B (wrong→right)
[images] Image 1, Image 2 (same question, in order)
```

### Output (fixed schema)

```
approach_id: Q14_A2            matches_specified: false
other_description: null
error_type: none               (enum: none, concept, formula, sign, arithmetic, setup, incomplete, unreadable)
error_step: null               (step number in the student's work)
checks: setup_correct, formula_recall, sign_handling, arithmetic, steps_complete,
        restarts (count), crossed_out_work, shortcut_used, units, legibility,
        hesitation, matches_reference_steps
confidence: 0.86
```

### Checks by code before saving

- `approach_id` must be in that question’s list; `error_type` must be in the enum.
- A ruling that contradicts the facts is flagged (for example “no error” on a wrong answer). S6 then uses only the fact-based diagnosis.
- Confidence below 0.7, invalid JSON or a failed check → the same prompt is re-run once on Sonnet 5.5.

**Stored as** `question_ruling` (attempt, question, approach\_id, matches\_specified, error\_type, error\_step, checks, confidence, model, prompt\_version, input\_hash).

**Size:** \~1.2k text tokens + 2 images × 1,728 tokens ≈ 4.7k input, \~400 output.

## AI 2 · Test insight (Layer 2)

Once per student per test, the AI turns the code-built test summary into a few findings and up to 3 actions. Code has already done every count. The AI explains what the numbers mean and how they link together.

### How the prompt is built from tables

| Prompt line | Source table | Rule (filter + cap) | att\_8812 · GT3 |
| --- | --- | --- | --- |
| Totals | `test_summary` | one line | 42 attempted, 29 correct, 13 wrong, 8 skipped; 178/180 min; last 10 min 1/4 correct |
| Sections | `test_summary_section` | one line per section: order, time vs class median, accuracy, saveable | Maths 1st 92 min (class 64) 55%; Physics 2nd 48 (55) 67%; Chem 3rd 38 (52) 81% |
| Weak concepts | `test_summary_concept` | only concepts with a wrong or slow card; max 4 | IBP 0/2 concept; def-int 2/3 slow method |
| Diagnosis counts | `test_summary_diagnosis` | non-zero counts only | correct\_normal 20, slow\_method 4, concept 5, calc 4, fast\_wrong 4, skips 8 |
| Time sinks | `test_summary_sink` | threshold (excess ≥ 3 min, or ≥ 2× median with excess ≥ 1.5 min), min 5 stored, max 10 sent, then “+N more, X min” | 6 sinks, Q14 top (8.5 min saveable) |
| Profile status | `behaviour_trait`, `concept_state` | items whose status changed this test (recurring / resolved), and whether last action was followed | Maths-first overrun recurring, fix not followed; easy-skip resolved |
| Last insight | `test_insight.headline` | previous test only, ≤ 20 words | GT2: def-int slow by substitution |

### Prompt sample

```
[instructions]
Write feedback for one student's test. Use only these numbers; do not compute new ones.
Return 2–5 findings, each with type, target, evidence refs, impact_min.
Return at most 3 actions, each action_id from the allowed list. Headline ≤ 20 words.

[totals] 42/50 attempted, 29 correct, 13 wrong, 8 skipped | 178/180 min | last 10 min: 1/4 correct
[sections] B1 Maths 1st 92 min (class 64) 55% saveable 21 | B2 Physics 2nd 48 (55) 67% | B3 Chem 3rd 38 (52) 81%
[concepts] C1 IBP 0/2 concept_error | C2 def-int 2/3 correct_but_slow_method
[sinks] E1 Q14 11.0 vs 2.5 min, substitution vs king's, saveable 8.5 | E2 Q47 7.5 skipped after long | ... (6)
[status] maths-first overrun: 4th test, last fix not followed | easy-chem skipping: resolved
[last] GT2: def-int slow by substitution
[allowed actions] reorder_sections, time_cap, practise_concept, practise_approach, review_last_10, ...
```

### Output (fixed schema)

```
headline: "Maths-first cost 28 min again; Chemistry squeezed; IBP sign errors"
findings:
  - type: section_order  target: Maths  evidence: [B1, B3]  impact_min: 28  confidence: 0.9
    text: "4th test starting with Maths; it ran 28 min over and Chemistry (81%) got 38 min"
  - type: slow_method  target: def-int  evidence: [E1, C2]  impact_min: 11
  - type: concept_error  target: IBP  evidence: [C1]
actions:
  - action_id: reorder_sections  text: "Start with Chemistry in GT4"
  - action_id: practise_approach  text: "5 definite integrals with king's property"
```

### Checks by code before saving

- Every number in the text must appear in the summary lines; every evidence ref must exist.
- Finding `type` and `target` must be known keys, because Layer 3 matches on them. `action_id` must be in the allowed list, because each action has a code check (“started with Chemistry?”).
- On failure: retry once, then fall back to template text built from the summary.

**Stored as** `test_insight` (attempt, headline, text, input\_hash, prompt\_version, model) and `test_finding` rows (type, target, evidence, impact, confidence, action\_id). Layer 3 reads the findings.

**Size:** \~1.2k input, \~400 output, text only.

## AI 3 · Pre-exam strategy

Before each test, code builds and scores candidate plans. The AI then picks one, adjusts it within ±10%, and explains it in the student’s terms. The prompt is \~1.15k tokens, built from the fixed-size profile and the last 5 test summaries.

### How the prompt is built from tables

| Prompt line | Source table | Rule (filter + cap) | s\_1042 before GT4 |
| --- | --- | --- | --- |
| Test | `test_layout` | one line | GT4, 180 min, +4/−1; Physics 17, Chemistry 17, Maths 16 |
| Trends | last 5 `test_summary_section` rows | direction: <3% flat, 3–10% “slowly”, >10% ↑/↓; kept only if gap vs class ≥ 15% or change ≥ 10%; max 4 | Maths time ↓ slowly 98→92, 28 over class; Chem accuracy ↑ to 81% |
| Behaviour: sections | `section_profile` | one line per section: usual position, time share vs target, accuracy, pace vs class | Maths usually 1st, 48% (target 36%), 58%, 1.6× |
| Behaviour: habits | `behaviour_trait` strength ≥ 0.4 | fixed label per trait\_id; max 3 | sticks >5 min on 2–3 questions; 6 changes per test |
| Behaviour: strengths | `behaviour_trait` (positive traits) | max 2 | reviews well; strong Chemistry first pass |
| Behaviour: work style | `skill_state` | only values ≥ 0.7 or ≤ 0.4 | rarely uses shortcuts; often restarts; neat working |
| Active problems | `behaviour_trait` active | label + (seen/5) + “fix not tried” if last action not followed; max 4 | maths-first overrun (4/5, fix not tried); rushes last 10 min (2/5) |
| Weak concepts | `concept_state` weak + `question_approach` | weak-concept → main error; weak-speed → “use {specified approach}”; max 3 | IBP (sign errors); def-int (slow: use king’s property) |
| Last insights | last 5 `test_insight.headline` | one line each | GT3 Maths-first cost 28 min … |
| Candidates | `candidate_plan` (code planner) | top 3 by expected marks | P1 118, P2 113, P3 104 |

### Prompt sample

```
[instructions]
You are a test strategy coach. Choose ONE candidate plan. You may change time boxes by at most 10%.
Use only rules from the allowed list. Explain in at most 3 lines, using this student's numbers.

[test] GT4, 180 min, +4/-1. Physics 17, Chemistry 17, Maths 16.
[trends, 5 tests] Maths time ↓ slowly 98→92 but 28 over class; Chem accuracy ↑ to 81%
[behaviour]
  Maths: usually 1st, 48% of time (target 36%), 58% accuracy, 1.6× class pace
  Physics: usually 2nd, 30% (target 33%), 66%, 1.1×
  Chemistry: usually last, 22% (target 31%), 80%, 0.8×
  habits: sticks >5 min on 2-3 questions; 6 answer changes/test (4 wrong→right, 2 right→wrong)
  strengths: reviews well; Chemistry first pass strong
  work style: rarely uses shortcuts; often restarts; neat working
[active problems] maths-first overrun (4/5, fix not tried); sticks >5 min (3/5); rushes last 10 min (2/5)
[weak concepts] IBP (sign errors); def-int (slow: use king's property)
[last insights] GT3 Maths-first cost 28 min, IBP sign errors | UT3 skipped 3 easy chem | ...
[candidates]
  P1: Chem→Phys→Maths | 45/60/65 +10 review | cap 4 min | expected 118
  P2: Chem→Maths→Phys | 45/65/60 +10 | cap 4 min | expected 113
  P3: Maths→Chem→Phys | 65/45/60 +10 | cap 4 min | expected 104
[allowed rules] first_pass_cap, mark_and_move, approach_first, last_n_review_only, section_order, ...
```

### Output (fixed schema)

```
chosen_plan: P1
adjustments: maths_box 65→62, review 10→13
rules:
  - first_pass_cap: "Skip any question after 4 min, mark it for review"
  - approach_first: "On definite integrals, try king's property first"
  - last_n_review_only: "Last 10 min: only marked questions, no new attempts"
why: "Chemistry is your best section (81%) but got squeezed last in 4 tests.
      Starting there banks marks early; Maths-first cost you 20+ min every time."
watch_for: ["IBP sign step", "stuck > 4 min"]
```

### Checks by code before saving

- Time boxes add up to ≤ 180; adjustments within ±10% of the chosen candidate; the order is a valid permutation; every rule comes from the allowed list.
- On failure: retry once, then serve the top candidate (P1) with template text.

**Stored as** `strategy_plan` (student, test, chosen plan, boxes, rules, why, input\_hash, prompt\_version). After the test, Layer 2 checks the plan against what actually happened, which sets “action followed” in the profile.

**Size:** \~1.15k input, \~400 output, text only.

## Rules shared by all AI blocks

All three blocks follow the same five rules, so a student always sees the same result and no prompt grows over time.

1. **Built by code, from templates.** The context builder fills fixed templates from stored rows, with a filter and a cap on every line. Same rows → same text → same `input_hash`.
2. **Fixed output schema, temperature 0.** Every field that later code depends on is an ID or an enum from a list we own (approach\_id, error\_type, finding type, action\_id, rule). The AI never invents names.
3. **Validated before saving.** Schema, allowed values, numbers matching the input. Failure → one retry → fallback (Sonnet for rulings; template text for insight and strategy).
4. **Generated once, served from storage.** Keyed by (subject, type, input\_hash, prompt\_version) in Postgres, hot copies in Redis; a per-key lock stops duplicate generation. There is no regenerate button. A new prompt\_version, or changed inputs such as a corrected answer key, produce a new key.
5. **Two run modes for every block.**
   - **Case A, batch:** the dispatcher writes JSONL files (one line per prompt, recordId = attempt + question) to S3 and starts one Bedrock batch job per \~20k prompts. Half price; plan for up to 24 h.
   - **Case B, one by one:** one SQS message per prompt (IDs only) → AI worker pods → Redis rate limiter within the tokens-per-minute quota → one Bedrock call each. Full price; time = tokens ÷ quota; results land one at a time.

### Cost per test (Haiku 5.5: $0.10 / $0.50 per million input / output tokens; batch 50% off)

| AI block | Calls (5k students) | Tokens per call (in / out) | Case A batch | Case B one by one | 100k students (A / B) |
| --- | --- | --- | --- | --- | --- |
| Question ruling | \~50,000 | 4.7k / 400 | \~$17 | \~$34 | \~$340 / \~$670 |
| Sonnet retries (\~1%) | \~500 | 4.7k / 400 | \~$3.5 | \~$7 | \~$70 / \~$135 |
| Test insight | 5,000 | 1.2k / 400 | \~$0.80 | \~$1.60 | \~$16 / \~$32 |
| Pre-exam strategy | 5,000 | 1.15k / 400 | \~$0.80 | \~$1.60 | \~$16 / \~$32 |
| **Total** |  |  | **\~$22** | **\~$44** | **\~$440 / \~$870** |

The photo ruling is about 80% of the cost. Triage keeps it at \~10 questions per student instead of every question with photos, which roughly halves it.
