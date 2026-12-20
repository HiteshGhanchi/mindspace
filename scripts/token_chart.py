"""Tokens vs tests chart for s_1042: naive dump vs Mindmap. Usage: python -m scripts.token_chart
Writes docs/token_chart.png and docs/token_proof.json (used by the System UI page)."""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from mindmap.ai import ledger_report, token_proof
from mindmap.common.settings import rules

DOCS = Path(__file__).resolve().parents[1] / "docs"
NAIVE, MM, INK, GRID = "#c2410c", "#0f766e", "#1f2933", "#d8dee4"


def main() -> None:
    rows = token_proof.series()
    strat = token_proof.strategy_tokens()
    budget_tok = rules()["tokens"]["prompt_budget"]
    x = [r["n_tests"] for r in rows]
    naive, mm = [r["naive"] for r in rows], [r["mindmap"] for r in rows]

    fig, (a1, a2) = plt.subplots(1, 2, figsize=(12, 4.6), dpi=150)
    for ax in (a1, a2):
        ax.grid(axis="y", color=GRID, lw=0.8)
        ax.set_axisbelow(True)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
        ax.set_xticks(x)
        ax.set_xlabel("tests taken by the student (s_1042)", color=INK)
    a1.plot(x, naive, color=NAIVE, lw=2.4, marker="o", ms=4, label="naive dump (all raw events + all past rulings)")
    a1.plot(x, mm, color=MM, lw=2.4, marker="o", ms=4, label="Mindmap insight prompt")
    a1.set_ylabel("prompt tokens for one call", color=INK)
    a1.set_title("Naive grows with every test; Mindmap does not", loc="left", fontsize=11, color=INK)
    a1.annotate(f"{naive[-1]:,}", (x[-1], naive[-1]), textcoords="offset points", xytext=(-8, 6), ha="right", color=NAIVE, fontsize=9)
    a1.annotate(f"{mm[-1]:,}", (x[-1], mm[-1]), textcoords="offset points", xytext=(-4, 8), ha="right", color=MM, fontsize=9)
    a1.legend(frameon=False, loc="upper left", fontsize=9)
    a1.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{int(v / 1000)}k"))

    a2.plot(x, mm, color=MM, lw=2.4, marker="o", ms=4, label="insight prompt (call #2)")
    if strat:
        a2.axhline(strat, color="#475569", lw=1.4, ls="--", label=f"strategy prompt (call #3), measured after 4 tests: {strat:,}")
    a2.axhline(budget_tok, color=NAIVE, lw=1.2, ls=":", label=f"budget {budget_tok:,}")
    a2.set_ylim(0, budget_tok * 1.15)
    a2.set_ylabel("prompt tokens for one call", color=INK)
    a2.set_title("Mindmap alone, same data, zoomed", loc="left", fontsize=11, color=INK)
    a2.legend(frameon=False, loc="lower right", fontsize=8)
    ratio = naive[-1] / mm[-1]
    fig.text(0.01, 0.01, f"Tests 1-4 are the real pipeline output (stored prompts match the in-memory path to within 5 tokens); "
             f"tests 5-10 simulate the same persona. At test 10 the naive prompt is {ratio:.0f}x larger.", fontsize=8, color="#52606d")
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    DOCS.mkdir(exist_ok=True)
    fig.savefig(DOCS / "token_chart.png")
    b = ledger_report.print_report()
    cum_naive, cum_mm = sum(naive), sum(mm)
    out = {"series": rows, "strategy_tokens": strat, "budget": b, "prompt_budget": budget_tok,
           "cumulative_naive_tokens": cum_naive, "cumulative_mindmap_tokens": cum_mm}
    (DOCS / "token_proof.json").write_text(json.dumps(out, indent=1))
    print("\n== tokens vs tests (s_1042) ==")
    print(f"{'tests':>5} {'naive':>9} {'mindmap':>8} {'ratio':>6}  source")
    for r in rows:
        print(f"{r['n_tests']:>5} {r['naive']:>9,} {r['mindmap']:>8,} {r['naive'] / r['mindmap']:>5.0f}x  {r['source']}")
    print(f"\nsum over 10 tests: naive {cum_naive:,} tokens vs Mindmap {cum_mm:,} ({cum_naive / cum_mm:.0f}x). "
          f"Strategy prompt: {strat:,} tokens (bounded by the fixed-size profile).")
    print(f"chart -> {DOCS / 'token_chart.png'}")


if __name__ == "__main__":
    main()
