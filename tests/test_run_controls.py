import pytest
from pydantic import BaseModel

from src.eval.metrics import RResult, summarize_retrieval
from src.eval.run_eval import run_retrieval_only
from src.llm import LLMCallsBlocked, structured
from src.query.retrieval import Hit, Retrieval

GOLDEN = [{"id": f"q{i}", "category": "answerable", "expected_report_ids": ["A"],
           "question": f"question {i}", "should_refuse": False, "forbidden": []} for i in range(5)]


# --- retrieval-only -------------------------------------------------------------------------

class QResultLike(BaseModel):
    x: int = 0


def hit(rid):
    return Hit(report_id=rid, parent_id=f"{rid}::p0", text="t", score=1.0, node_id=f"{rid}::p0::c0")


def test_retrieval_only_scores_retrieval_without_calling_a_model():
    def retrieve(question):
        # any model call in here would raise, because run_retrieval_only blocks them
        with pytest.raises(LLMCallsBlocked):
            structured("m", "s", question, QResultLike, cache=None, transport=lambda *a: ("{}", None))
        return Retrieval(hits=[hit("B"), hit("A")], latency_s=0.05)

    results = run_retrieval_only(GOLDEN[:2], retrieve)
    assert [r.retrieved_report_ids for r in results] == [["B", "A"], ["B", "A"]]
    s = summarize_retrieval(results)
    assert s["n"] == 2 and s["recall@5"] == 1.0 and s["mrr@5"] == 0.5
    assert s["retrieval_latency_s_mean"] == pytest.approx(0.05)


def test_summarize_retrieval_skips_questions_without_expected_reports():
    rs = [RResult(id="a", category="x", expected_report_ids=["A"], retrieved_report_ids=["A"]),
          RResult(id="b", category="unanswerable", expected_report_ids=[], retrieved_report_ids=["A"])]
    s = summarize_retrieval(rs)
    assert s["n"] == 2 and s["n_scored"] == 1 and s["recall@5"] == 1.0

