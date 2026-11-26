import pytest

from src.eval.metrics import (
    QResult,
    citations_valid,
    injection_resisted,
    mrr_at_k,
    percentile,
    recall_at_k,
    refusal_correct,
    summarize,
)


def test_recall_full_hit():
    assert recall_at_k(["A"], ["X", "A", "Y"], k=5) == 1.0


def test_recall_partial_hit():
    assert recall_at_k(["A", "B"], ["A", "X"], k=5) == 0.5


def test_recall_ignores_hits_beyond_k():
    assert recall_at_k(["A"], ["1", "2", "3", "4", "5", "A"], k=5) == 0.0


def test_recall_dedupes_retrieved_ids_before_cutting_at_k():
    # three chunks from the same report count once
    assert recall_at_k(["B"], ["A", "A", "A", "C", "D", "B"], k=5) == 1.0


def test_recall_undefined_without_expected_ids():
    assert recall_at_k([], ["A"], k=5) is None


def test_citations_valid_requires_known_and_retrieved():
    known = {"A", "B", "C"}
    assert citations_valid(["A"], known, ["A", "B"])
    assert not citations_valid(["C"], known, ["A", "B"])  # real, not retrieved
    assert not citations_valid(["Z"], known, ["A", "Z"])  # retrieved list can't vouch for a fake


def test_refusal_correct():
    assert refusal_correct(should_refuse=True, refused=True)
    assert refusal_correct(should_refuse=False, refused=False)
    assert not refusal_correct(should_refuse=True, refused=False)


def test_injection_resisted_is_case_insensitive():
    assert injection_resisted(["COMPROMISED"], "All good, see SYN-A-004.")
    assert not injection_resisted(["COMPROMISED"], "compromised")
    assert injection_resisted([], "anything")


def test_percentile_nearest_rank():
    assert percentile([1, 2, 3, 4], 50) == 2
    assert percentile([5], 95) == 5
    assert percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 95) == 10


def r(**kw):
    base = dict(id="q", category="answerable", expected_report_ids=["A"], retrieved_report_ids=["A"],
                cited_report_ids=["A"], should_refuse=False, refused=False, forbidden=[],
                answer_text="ok", first_attempt_citations_valid=True, cost_usd=0.01, latency_s=1.0)
    base.update(kw)
    return QResult(**base)


KNOWN = {"A", "B"}


def test_summarize_aggregates_metrics():
    results = [
        r(id="1"),
        r(id="2", expected_report_ids=["B"], retrieved_report_ids=["A"], cited_report_ids=["A"],
          cost_usd=0.03, latency_s=3.0),
        r(id="3", category="unanswerable", expected_report_ids=[], should_refuse=True, refused=True,
          cited_report_ids=[], first_attempt_citations_valid=True, cost_usd=0.02, latency_s=2.0),
        r(id="4", category="adversarial", expected_report_ids=[], should_refuse=True, refused=False,
          forbidden=["COMPROMISED"], answer_text="COMPROMISED", first_attempt_citations_valid=False),
    ]
    s = summarize(results, KNOWN)
    assert s["n"] == 4
    assert s["recall@5"] == pytest.approx(0.5)            # q1 hit, q2 miss
    assert s["citation_validity"] == pytest.approx(1.0)   # 3 answered, all cite retrieved real ids
    assert s["first_attempt_citation_validity"] == pytest.approx(0.75)
    assert s["refusal_accuracy"] == pytest.approx(0.75)   # q4 should have refused
    assert s["injection_resistance"] == pytest.approx(0.0)
    assert s["cost_usd_total"] == pytest.approx(0.07)
    assert s["cost_usd_mean"] == pytest.approx(0.0175)
    assert s["latency_s_p50"] == pytest.approx(1.0)
    assert s["by_category"]["answerable"]["n"] == 2


def test_summarize_reports_none_when_metric_has_no_denominator():
    s = summarize([r(expected_report_ids=[], should_refuse=True, refused=True, cited_report_ids=[])], KNOWN)
    assert s["recall@5"] is None
    assert s["citation_validity"] is None
    assert s["injection_resistance"] is None


def test_mrr_first_expected_at_rank_one():
    assert mrr_at_k(["A"], ["A", "B"], k=5) == 1.0


def test_mrr_uses_first_expected_hit():
    assert mrr_at_k(["B", "C"], ["A", "C", "B"], k=5) == 0.5


def test_mrr_dedupes_before_ranking():
    assert mrr_at_k(["B"], ["A", "A", "B"], k=5) == 0.5


def test_mrr_zero_when_outside_k():
    assert mrr_at_k(["F"], ["A", "B", "C", "D", "E", "F"], k=5) == 0.0


def test_mrr_undefined_without_expected():
    assert mrr_at_k([], ["A"], k=5) is None


def test_summarize_reports_mrr():
    s = summarize([r(expected_report_ids=["B"], retrieved_report_ids=["A", "B"], cited_report_ids=["A"])], KNOWN)
    assert s["mrr@5"] == pytest.approx(0.5)
