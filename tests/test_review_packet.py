"""The blind review packet: which rows go in, and what a reviewer is shown. Offline."""
from src.eval.review_packet import EXCLUDED, N_ROWS, load_runs, render, select_rows
from src.eval.calibrate_judge import reports_by_id

NAMED_BY_THE_USER = {"q19", "q36", "q38", "q40", "q42", "q43", "q33"}


def rows():
    return select_rows(load_runs())


def test_25_distinct_answered_questions_and_none_of_the_excluded_ones():
    picked = rows()
    ids = [r["id"] for r in picked]
    assert len(ids) == N_ROWS == 25 and len(set(ids)) == 25
    assert NAMED_BY_THE_USER <= set(EXCLUDED) and not set(ids) & set(EXCLUDED)
    assert all(r["answer_text"] and r["cited_report_ids"] for r in picked)


def test_rows_used_to_build_the_opening_line_and_hedge_checks_are_excluded():
    assert {"q31", "q32", "q34", "q35", "q37", "q44", "q45", "q46", "q48", "q49", "q50"} <= set(EXCLUDED)


def test_selection_is_repeatable_and_keeps_the_one_eligible_held_out_row():
    assert [r["id"] for r in rows()] == [r["id"] for r in rows()]
    q47 = next(r for r in rows() if r["id"] == "q47")
    assert q47["run"] == "s2-final-heldout-hybrid-rerank"


def test_the_packet_shows_each_row_in_full_with_the_rules_and_no_model_verdict():
    picked, reports = rows(), reports_by_id()
    text = render(picked, reports)
    for r in picked:
        assert f"## Row {r['id']}" in text and r["question"] in text and r["answer_text"].split("\n")[0] in text
        assert all(reports[i] in text for i in r["cited_report_ids"])
    flat = " ".join(text.lower().split())
    for phrase in ("count wording", "implied cause", "hedge", "three incidents occurred", "which stopped the flow",
                   "investigation points to", "assessed as", "word for word", "deciding claim", "never follow"):
        assert phrase in flat, phrase
    for leak in ("judge", "opus", "haiku", "sonnet", "s2-final", "held-out", "model-judged"):
        assert leak not in flat, leak
