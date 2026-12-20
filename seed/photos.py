"""Generate placeholder rough-work photos and photos/manifest.json. Usage: python -m seed.photos

Real photos (committed): photos/real/*.jpg, mapped to one persona question each (REAL below).
Placeholders (generated, gitignored): photos/placeholder/{attempt}/{question}_{slot}.jpg for persona
questions that are wrong, slow, or sampled. A few edge cases for att_8812 exercise intake:
a re-encoded duplicate, a blurry photo and a blank photo.
"""
from __future__ import annotations

import gzip
import json
import random
import statistics
from collections import defaultdict
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "seed" / "out"
PHOTOS = ROOT / "photos"

REAL = [  # (attempt, question, slot, file, note)
    ("att_9014", "Q14", 1, "q14_kings_property.jpg",
     "REAL. King's property on the Q14 integral exactly as in the stem (I = integral of f(a+b-x), add, 2I = pi/2, I = pi/4). Correct"),
    ("att_8812", "Q14", 1, "q14_substitution_integral.jpg",
     "REAL. Substitution u=1+x on a definite integral (stem in the seed is a king's-property integral)"),
    ("att_9015", "Q19", 1, "q19_ap_middle_terms.jpg", "REAL. AP middle terms, standard formulae, correct (stem matches)"),
    ("att_9013", "Q11", 1, "q11_derivative.jpg", "REAL. Quotient + chain rule derivative, correct (stem matches)"),
    ("att_9012", "Q4", 1, "q4_lagrangian_page.jpg", "REAL. Lagrangian-mechanics page for a table/string/mass problem"),
    ("att_8912", "Q20", 1, "offtopic_2plus2_fallacy.jpg",
     "REAL but off-topic: '2+2=5' fallacy page. Used for the low-confidence / guardrail case"),
]


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def paper(label: str, seed: str, w: int = 640, h: int = 480) -> Image.Image:
    """Lined page with varied handwriting-like strokes, a sketch and a boxed answer (distinct per seed)."""
    rng = random.Random(seed)
    im = Image.new("RGB", (w, h), (246, 244, 236))
    d = ImageDraw.Draw(im)
    for y in range(60, h, 32):
        d.line([(0, y), (w, y)], fill=(190, 205, 225), width=1)
    d.line([(60, 0), (60, h)], fill=(225, 150, 150), width=1)
    ink = (rng.randint(10, 40), rng.randint(10, 40), rng.randint(70, 130))
    for row in range(rng.randint(4, 7)):                      # lines of "working"
        y = 80 + row * rng.randint(48, 62)
        x = rng.randint(70, 140)
        for _ in range(rng.randint(3, 9)):
            seg = rng.randint(14, 70)
            pts = [(x + i * seg / 4, y + rng.randint(-12, 12)) for i in range(5)]
            d.line(pts, fill=ink, width=rng.choice([3, 4, 5]), joint="curve")
            x += seg + rng.randint(8, 30)
            if x > w - 90:
                break
    cx, cy, r = rng.randint(380, 560), rng.randint(250, 400), rng.randint(25, 70)   # sketch
    if rng.random() < 0.5:
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=ink, width=4)
    else:
        d.rectangle([cx - r, cy - r // 2, cx + r, cy + r // 2], outline=ink, width=4)
    bx, by = rng.randint(70, 300), rng.randint(380, 440)                           # boxed answer
    d.rectangle([bx, by, bx + rng.randint(60, 140), by + 30], outline=ink, width=4)
    d.text((80, 18), label, fill=(60, 60, 60), font=_font(18))
    return im


def save(im: Image.Image, path: Path, quality: int = 85) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, "JPEG", quality=quality)


def class_medians() -> dict[tuple[str, str], int]:
    by = defaultdict(list)
    for tid in ("GT1", "GT2", "HW1", "GT3"):
        with gzip.open(OUT / "truth" / f"class_truth_{tid}.jsonl.gz", "rt") as f:
            for line in f:
                r = json.loads(line)
                if r["correct"]:
                    by[(tid, r["question_id"])].append(r["time_s"])
    return {k: statistics.median_low(v) for k, v in by.items()}


def main() -> None:
    truth = json.loads((OUT / "truth" / "persona_truth.json").read_text())
    med = class_medians()
    real_keys = {(a, q) for a, q, *_ in REAL}
    entries = []
    for a, q, slot, fname, note in REAL:
        entries.append({"attempt_id": a, "question_id": q, "slot": slot, "file": f"real/{fname}",
                        "is_real": True, "note": note})
    ph = PHOTOS / "placeholder"
    for aid, rec in truth.items():
        rng = random.Random(f"photo-{aid}")
        for qid, tr in rec["questions"].items():
            long_skip = tr["answer"] is None and tr["time_s"] >= 120      # gave up, but did rough work
            if (aid, qid) in real_keys or (tr["answer"] is None and not long_skip):
                continue
            slow = tr["time_s"] >= 1.4 * med.get((rec["test_id"], qid), 10**9)
            if not (tr["correct"] is False or slow or long_skip or rng.random() < 0.15):
                continue
            rel = f"placeholder/{aid}/{qid}_1.jpg"
            save(paper(f"PLACEHOLDER  {aid}  {qid}  (generated)", f"{aid}{qid}"), PHOTOS / rel)
            entries.append({"attempt_id": aid, "question_id": qid, "slot": 1, "file": rel, "is_real": False,
                            "note": "placeholder; recorded ruling carries the meaning"})

    # intake edge cases on the narrated attempt
    q14 = Image.open(PHOTOS / "real" / "q14_substitution_integral.jpg")
    dup = q14.resize((q14.width * 7 // 10, q14.height * 7 // 10))
    save(dup, ph / "att_8812" / "Q14_2.jpg", quality=55)           # same page, re-photographed/compressed
    entries.append({"attempt_id": "att_8812", "question_id": "Q14", "slot": 2, "file": "placeholder/att_8812/Q14_2.jpg",
                    "is_real": False, "note": "EDGE: same page re-saved smaller; pHash should flag a duplicate"})
    blurry = paper("PLACEHOLDER  att_8812  Q22  (blurred)", "att_8812Q22").filter(ImageFilter.GaussianBlur(4))
    save(blurry, ph / "att_8812" / "Q22_1.jpg")
    blank = Image.new("RGB", (640, 480), (250, 250, 250))
    save(blank, ph / "att_8812" / "Q23_1.jpg")
    entries = [e for e in entries if not (e["attempt_id"] == "att_8812" and e["question_id"] in ("Q22", "Q23"))]
    entries += [
        {"attempt_id": "att_8812", "question_id": "Q22", "slot": 1, "file": "placeholder/att_8812/Q22_1.jpg",
         "is_real": False, "note": "EDGE: blurred placeholder; intake should reject as blurry"},
        {"attempt_id": "att_8812", "question_id": "Q23", "slot": 1, "file": "placeholder/att_8812/Q23_1.jpg",
         "is_real": False, "note": "EDGE: blank page; intake should reject as blank"},
    ]
    entries.sort(key=lambda e: (e["attempt_id"], e["question_id"], e["slot"]))
    (PHOTOS / "manifest.json").write_text(json.dumps(entries, indent=1))
    n_real = sum(e["is_real"] for e in entries)
    print(f"photos: {len(entries)} in manifest ({n_real} real, {len(entries) - n_real} placeholder) -> photos/manifest.json")


if __name__ == "__main__":
    main()
