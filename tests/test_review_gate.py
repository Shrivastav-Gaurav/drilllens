"""The gate on the 25 reviewed rows: pass rule and inputs. Offline."""
from src.eval.review_gate import gate_result, gate_rows


def rows(agree=25, false_pass=0, false_fail=0):
    out = [{"id": f"a{i}", "reviewer": "faithful", "judge": "faithful"} for i in range(agree)]
    out += [{"id": f"p{i}", "reviewer": "unfaithful", "judge": "faithful"} for i in range(false_pass)]
    out += [{"id": f"f{i}", "reviewer": "faithful", "judge": "unfaithful"} for i in range(false_fail)]
    return out


def test_pass_needs_23_agreements_and_at_most_one_false_pass():
    assert gate_result(rows(23, 1, 1))["passed"]
    assert gate_result(rows(23, 0, 2))["passed"]
    assert not gate_result(rows(23, 2, 0))["passed"]
    assert not gate_result(rows(22, 0, 3))["passed"]


def test_counts_are_reported():
    g = gate_result(rows(22, 1, 2))
    assert (g["n"], g["agree"], g["false_passes"], g["false_fails"]) == (25, 22, 1, 2)
    assert g["disagreements"] == ["p0", "f0", "f1"]


def test_an_unjudged_row_cannot_pass():
    assert not gate_result(rows(24))["passed"]


def test_gate_rows_are_the_25_reviewed_rows_with_answers_and_reviewer_verdicts():
    got = gate_rows()
    assert len(got) == 25 and all(r["answer_text"] and r["cited_report_ids"] for r in got)
    by_id = {r["id"]: r["reviewer"] for r in got}
    assert (by_id["q16"], by_id["q22"], by_id["q58"]) == ("unfaithful", "faithful", "unfaithful")
