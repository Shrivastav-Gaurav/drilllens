"""The pre-registered blind check: draw, sheet and pass rule. Offline."""
from src.eval.blind_check import EXCLUDED, N, SEED, draw, render_sheet, score

REPORTS = {"R-1": "Lost returns at 629 m."}


def run(*ids, refused=(), verdict="unfaithful"):
    return {"results": [{"id": i, "refused": i in refused, "answer_text": f"answer {i}", "cited_report_ids": ["R-1"],
                         "faithfulness": {"verdict": verdict, "reason": "SECRET-REASON"}} for i in ids]}


TUNE = run(*[f"q{i:02d}" for i in range(1, 31)], refused=("q02",))
HELD = run(*[f"q{i:02d}" for i in range(41, 61)], refused=("q42",))


def test_seed_size_and_exclusions_are_the_registered_ones():
    assert (SEED, N) == (20261208, 12)
    assert set(EXCLUDED) == {"q16", "q22", "q58", "q34", "q36", "q37", "q38", "q43", "q44", "q46", "q48", "q49", "q50"}


def test_the_draw_is_repeatable_and_skips_refusals_but_not_previously_labelled_ids():
    picked = draw([HELD])
    ids = [r["id"] for r in picked]
    assert ids == [r["id"] for r in draw([HELD])] and len(ids) == len(set(ids)) == 12
    assert "q42" not in ids
    # the deviation: ids the person labelled before are eligible, as new answer rows
    assert any(i in EXCLUDED for i in ids)
    # the originally registered exclusions still work when asked for
    assert not {r["id"] for r in draw([HELD], exclude=EXCLUDED)} & set(EXCLUDED)


def test_tuning_rows_are_not_in_the_pool_when_only_the_held_out_run_is_given():
    assert all(r["id"] in {x["id"] for x in HELD["results"]} for r in draw([HELD]))


def test_the_sheet_has_question_answer_and_reports_but_nothing_from_the_judge():
    picked = draw([HELD])
    sheet = render_sheet(picked, {r["id"]: f"question {r['id']}" for r in picked}, REPORTS)
    for r in picked:
        assert f"## Row {r['id']}" in sheet and f"question {r['id']}" in sheet and r["answer_text"] in sheet
    assert "Lost returns at 629 m." in sheet
    assert "SECRET-REASON" not in sheet and "judge" not in sheet.lower() and "score" not in sheet.lower()


def labels(faithful=12):
    return {f"r{i}": "faithful" if i < faithful else "unfaithful" for i in range(12)}


def test_pass_needs_10_of_12_and_at_most_one_false_pass():
    mine = labels(faithful=9)                                   # r9, r10, r11 unfaithful
    assert score(mine, dict(mine))["passed"]
    one_pass_one_fail = {**mine, "r9": "faithful", "r0": "unfaithful"}
    got = score(mine, one_pass_one_fail)
    assert got["passed"] and (got["agree"], got["false_passes"], got["false_fails"]) == (10, 1, 1)
    assert not score(mine, {**mine, "r9": "faithful", "r10": "faithful"})["passed"]          # two false passes
    assert not score(mine, {**mine, "r0": "unfaithful", "r1": "unfaithful", "r2": "unfaithful"})["passed"]


def test_nothing_is_scored_until_all_12_are_labelled():
    mine = {**labels(), "r3": ""}
    assert score(mine, labels()) is None
    assert score({k: v for k, v in labels().items() if k != "r5"}, labels()) is None
