"""Show AI CALL #1 for att_8812 Q14: the exact prompt, the ruling, the tokens, and the cache proof."""
from __future__ import annotations

import json
import sys

from mindmap.ai import tokens
from mindmap.analysis import s4_ruling
from mindmap.common import db
from mindmap.common.settings import rules, settings


def main(attempt: str = "att_8812", qid: str = "Q14") -> None:
    with db.connect() as con:
        item = next(i for i in s4_ruling.load_inputs(con, [attempt]) if i["question_id"] == qid)
        system, user = s4_ruling.prompt_for(item)
        imgs = s4_ruling.fetch_images(item)
        print(f"== AI CALL #1 (ruling) for {attempt} {qid}   model={settings().ai_model_main}   mode={settings().ai_mode} ==\n")
        print("--- system prompt (fixed for every ruling call) ---")
        print(system)
        print("\n--- user prompt (this question only) ---")
        print(user)
        side = rules()["ai"]["image_max_side"]
        img_tok = sum(tokens.image_tokens(w, h, side) for _, w, h in imgs)
        print(f"\n--- attached: {len(imgs)} photo(s), sizes {[(w, h) for _, w, h in imgs]} after downscale to {side}px ---")
        t_sys, t_user = tokens.count_text(system), tokens.count_text(user)
        print(f"\nPROMPT TOKENS (estimate): system {t_sys} + user text {t_user} + image {img_tok} = {t_sys + t_user + img_tok}")
        print("what is NOT in the prompt: raw events, event_ids, other questions, past tests, other photos.\n")

        r = con.execute("SELECT approach_id, matches_specified, other_description, error_type, error_step, confidence, "
                        "model, retried_on_sonnet, checks FROM ai_ruling WHERE attempt_id=%s AND question_id=%s",
                        (attempt, qid)).fetchone()
        print("--- ruling stored in ai_ruling (validated by Pydantic; approach_id checked against the list) ---")
        print(json.dumps(dict(zip(["approach_id", "matches_specified", "other_description", "error_type", "error_step",
                                   "confidence", "model", "retried_on_sonnet"], r[:8])), indent=1))
        print("checks:", {k: v for k, v in r[8].items()})
        led = con.execute("SELECT input_tokens, output_tokens, cost_usd, ai_mode FROM token_ledger WHERE subject=%s "
                          "AND prompt_type='ruling' AND NOT cache_hit ORDER BY id DESC LIMIT 1",
                          (f"{attempt}:{qid}",)).fetchone()
        print(f"\nTOKEN LEDGER row: input={led[0]} output={led[1]} cost=${led[2]} mode={led[3]} (recorded mode: tokens are estimates)")

        print("\n--- guardrail cases in the recorded data ---")
        for a, q, note in [("att_8812", "Q15", "Haiku returned approach_id 'Q15_A9' (not in the list) -> rejected"),
                           ("att_8813", "Q17", "Haiku confidence 0.58 < 0.7 -> retried"),
                           ("att_8912", "Q20", "off-topic photo, both models unsure -> stays low confidence")]:
            x = con.execute("SELECT approach_id, error_type, confidence, model, retried_on_sonnet FROM ai_ruling "
                            "WHERE attempt_id=%s AND question_id=%s", (a, q)).fetchone()
            print(f"  {a} {q}: {note}\n      final: {x}")

        before = con.execute("SELECT count(*) FROM token_ledger WHERE NOT cache_hit AND prompt_type='ruling'").fetchone()[0]
        con.commit()
    pers = ["att_8812", "att_8813", "att_8814", "att_8815", "att_8912", "att_8913", "att_8914", "att_8915",
            "att_9012", "att_9013", "att_9014", "att_9015"]
    tests = {"GT1": [], "GT2": [], "HW1": [], "GT3": []}
    with db.connect() as con:
        for a, t in con.execute("SELECT attempt_id, test_id FROM attempt WHERE attempt_id = ANY(%s)", (pers,)):
            tests[t].append(a)
    for t, ids in tests.items():
        s4_ruling.run_bundle(t, sorted(ids))
    with db.connect() as con:
        after = con.execute("SELECT count(*) FROM token_ledger WHERE NOT cache_hit AND prompt_type='ruling'").fetchone()[0]
        hits = con.execute("SELECT count(*) FROM token_ledger WHERE cache_hit AND prompt_type='ruling'").fetchone()[0]
    print(f"\n--- cache proof: re-ran S4 for all 12 persona attempts ---\n  new model calls: {after - before}   cache hits served: {hits}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
