from mindmap.orchestrator.bundles import split
from mindmap.orchestrator.stages import BY_NAME, STAGES


def test_split_makes_bundles_of_100():
    ids = [f"a{i}" for i in range(203)]
    b = split(ids, 100)
    assert [len(x) for x in b] == [100, 100, 3] and sum(b, []) == ids


def test_stage_dependencies_form_one_ordered_chain_with_barriers():
    names = [s.name for s in STAGES]
    assert names == ["s1_facts", "s2_class_stats", "s3_triage", "s4_ruling", "s5_approach", "s6_cards",
                     "l2_summary", "l2_insight", "l3_profile"]
    for i, s in enumerate(STAGES):
        assert (s.needs is None) == (i == 0)
        if s.needs:
            assert names.index(s.needs) == i - 1                  # each stage waits for the one before it
    # class-wide stages are single jobs (barriers); per-student work is bundled
    assert BY_NAME["s2_class_stats"].kind == "single" and BY_NAME["s5_approach"].kind == "single"
    assert all(BY_NAME[n].kind == "fan_out" for n in ("s1_facts", "s3_triage", "s4_ruling", "s6_cards", "l2_insight", "l3_profile"))
