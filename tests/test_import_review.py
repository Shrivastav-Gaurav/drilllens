"""Importing a reviewer's tables: quote checks and three-way disagreements. Offline."""
from src.eval.import_review import check_review, disagreements, load_packet_rows, parse_review

ROWS = {
    "q01": {"cited_report_ids": ["R-1", "R-2"], "judge": "unfaithful", "judge_reason": "The depth is wrong. More.",
            "opus": None},
    "q02": {"cited_report_ids": ["R-1"], "judge": "faithful", "judge_reason": "All supported.", "opus": None},
}
REPORTS = {"R-1": "Lost returns at 629 m.\nLosses cured within 2 hrs.", "R-2": "String stuck at 1316 m."}

GOOD = """
Some preamble from the reviewer.

| id | claim | label | quote |
|----|-------|-------|-------|
| q01 | losses at 629 m | supported | "lost returns at 629 m." |
| q01 | stuck at 1316 m | **supported** | String stuck at 1316 m. |
| q02 | cured in 5 hrs | unsupported | Losses cured within 2 hrs. |

| id | verdict | deciding claim |
|----|---------|----------------|
| q01 | faithful | none |
| q02 | Unfaithful | cured in 5 hrs |
"""


def problems(text, rows=ROWS):
    return check_review(parse_review(text), rows, REPORTS)


def test_both_tables_are_read_and_markdown_dressing_is_removed():
    p = parse_review(GOOD)
    assert [c["id"] for c in p["claims"]] == ["q01", "q01", "q02"]
    assert p["claims"][0]["quote"] == "lost returns at 629 m." and p["claims"][1]["label"] == "supported"
    assert p["verdicts"][1] == {"id": "q02", "verdict": "unfaithful", "deciding": "cured in 5 hrs"}
    assert problems(GOOD) == []


def test_a_quote_that_is_not_in_the_cited_text_is_listed():
    out = problems(GOOD.replace("String stuck at 1316 m.", "String stuck at 1999 m."))
    assert len(out) == 1 and "q01" in out[0] and "not word for word" in out[0] and "1999" in out[0]


def test_a_quote_from_a_report_the_row_does_not_cite_is_listed():
    out = problems(GOOD.replace("| q02 | cured in 5 hrs | unsupported | Losses cured within 2 hrs. |",
                                "| q02 | cured in 5 hrs | unsupported | String stuck at 1316 m. |"))
    assert len(out) == 1 and "q02" in out[0]


def test_not_found_is_fine_for_an_unsupported_claim_only():
    assert problems(GOOD.replace("unsupported | Losses cured within 2 hrs.", "unsupported | NOT FOUND")) == []
    out = problems(GOOD.replace("| \"lost returns at 629 m.\" |", "| NOT FOUND |"))
    assert len(out) == 1 and "supported claim has no quote" in out[0]


def test_verdicts_that_contradict_the_claim_labels_are_listed():
    out = problems(GOOD.replace("| q01 | faithful | none |", "| q01 | unfaithful | x |"))
    assert out == ["q01: verdict is unfaithful but no claim is labelled unsupported"]
    out = problems(GOOD.replace("| q02 | Unfaithful | cured in 5 hrs |", "| q02 | faithful | none |"))
    assert out == ["q02: verdict is faithful but a claim is labelled unsupported"]


def test_missing_unknown_duplicate_and_badly_labelled_rows_are_listed():
    out = " / ".join(problems(GOOD.replace("| q02 | Unfaithful | cured in 5 hrs |",
                                           "| q99 | faithful | none |\n| q01 | maybe | none |")))
    assert "q02: no verdict" in out and "q99: not a row in the packet" in out
    assert "q01: more than one verdict" in out and "'maybe'" in out


def test_disagreements_get_two_plain_lines_each_and_agreements_are_left_out():
    out = disagreements(parse_review(GOOD), ROWS)
    assert [d["id"] for d in out] == ["q01", "q02"]
    first, second = out[0]["summary"]
    assert "judge says unfaithful" in first and "reviewer says faithful" in first and "Opus: no label" in first
    assert "The depth is wrong." in second and "More." not in second
    agree = {"q01": {**ROWS["q01"], "judge": "faithful"}, "q02": {**ROWS["q02"], "judge": "unfaithful"}}
    assert disagreements(parse_review(GOOD), agree) == []


def test_an_opus_label_that_differs_counts_as_a_disagreement():
    rows = {"q01": {**ROWS["q01"], "judge": "faithful", "opus": "unfaithful"},
            "q02": {**ROWS["q02"], "judge": "unfaithful"}}
    out = disagreements(parse_review(GOOD), rows)
    assert [d["id"] for d in out] == ["q01"] and "Opus says unfaithful" in out[0]["summary"][0]


def test_a_quote_check_failure_is_marked_on_the_row():
    out = disagreements(parse_review(GOOD.replace("String stuck at 1316 m.", "made up")), ROWS, {"q01"})
    assert "reviewer quotes failed" in out[0]["summary"][0] and len(out[0]["summary"]) == 2


def test_packet_rows_load_with_saved_judge_verdicts():
    rows = load_packet_rows()
    assert len(rows) == 25 and all(r["judge"] in ("faithful", "unfaithful") for r in rows.values())
    assert all(r["cited_report_ids"] and r["judge_reason"] for r in rows.values())
