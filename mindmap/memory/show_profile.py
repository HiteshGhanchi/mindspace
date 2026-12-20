"""M9 example: how each persona's profile moves from GT1 to GT3, and that its size stays fixed."""
from __future__ import annotations

from mindmap.common import db

TESTS = ["GT1", "GT2", "HW1", "GT3"]
NAMES = {"s_1042": "Aarav (Maths-first overrunner)", "s_2077": "Diya (careless fast)", "s_3110": "Kabir (improver)"}


def chip(d: dict | None) -> str:
    if not d or not d["seen"] and d["st"] == "new":
        return "-"
    return f"{d['st']}" + (f"({d['seen']}x)" if d["seen"] else "")


def main() -> None:
    with db.connect() as con:
        for sid, label in NAMES.items():
            snaps = {t: s for t, s in con.execute("SELECT test_id, snapshot FROM profile_snapshot WHERE student_id=%s", (sid,))}
            print(f"\n=== {sid} {label} ===")
            print(f"{'':<26}" + "".join(f"{t:<16}" for t in TESTS))
            print(f"{'profile rows (fixed)':<26}" + "".join(f"{snaps[t]['rows']:<16}" for t in TESTS))
            print(f"{'profile JSON bytes':<26}" + "".join(f"{snaps[t]['bytes']:<16}" for t in TESTS))
            names = {"traits": set(), "skills": set(), "concepts": set()}
            for kind in names:
                for t in TESTS:
                    for n, d in snaps[t][kind].items():
                        if d["seen"] or d["st"] != "new":
                            names[kind].add(n)
            for kind in ("traits", "skills"):
                print(f"-- {kind} (status chip, times seen)")
                for n in sorted(names[kind]):
                    cells = [chip(snaps[t][kind].get(n)) for t in TESTS]
                    if any(c != "-" for c in cells):
                        print(f"{n:<26}" + "".join(f"{c:<16}" for c in cells))
            print("-- concepts that were ever a problem (mastery, status)")
            for n in sorted(names["concepts"]):
                cells = []
                for t in TESTS:
                    d = snaps[t]["concepts"].get(n)
                    cells.append("-" if not d or d["c"] == 0 else f"{d['v']:.2f} {d['st']}")
                if any(snaps[t]["concepts"].get(n, {"seen": 0})["seen"] for t in TESTS):
                    print(f"{n:<26}" + "".join(f"{c:<16}" for c in cells))
            print("-- actions: given after a test, judged on a later one (action_followed)")
            for t in TESTS:
                for g in snaps[t]["given"]:
                    print(f"  after {t}: told to {g['action']}:{g['target']}")
                for j in snaps[t]["judged"]:
                    verdict = "FOLLOWED" if j["followed"] else "NOT followed"
                    print(f"  at    {t}: {j['action']:<40} -> {verdict}   (row {j['row']})")
        print("\n=== sizes: rows per student table, same for every student and every test ===")
        for t in ("concept_state", "skill_state", "section_profile", "behaviour_trait"):
            print(f"  {t:<17}", con.execute(f"SELECT student_id, count(*) FROM {t} GROUP BY 1 ORDER BY 1").fetchall())


if __name__ == "__main__":
    main()
