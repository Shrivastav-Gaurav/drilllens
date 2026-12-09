import importlib

import pytest
from pydantic import BaseModel

from src.eval.metrics import QResult, RResult, summarize_retrieval
from src.eval.run_eval import Budget, run_questions, run_retrieval_only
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


# --- spend cap ------------------------------------------------------------------------------

def fake_result(q, cost):
    return QResult(id=q["id"], category="answerable", expected_report_ids=["A"], retrieved_report_ids=["A"],
                   cited_report_ids=["A"], should_refuse=False, refused=False, cost_usd=cost)


def test_budget_is_exhausted_once_spend_reaches_the_cap():
    b = Budget(max_usd=1.0)
    b.charge(0.4)
    assert not b.exhausted
    b.charge(0.6)
    assert b.exhausted


def test_run_stops_before_a_question_projected_to_exceed_the_cap():
    asked = []

    def ask_one(q):
        asked.append(q["id"])
        return fake_result(q, cost=0.4)

    budget = Budget(max_usd=1.0)
    results, stop = run_questions(GOLDEN, ask_one, budget)
    assert asked == ["q0", "q1"]                  # 0.4, 0.8; q2 projected at 0.8 + 0.4 > 1.0
    assert budget.spent_usd <= 1.0                # never over the cap
    assert "spend cap" in stop and "$1.00" in stop and "2/5" in stop and "$0.4000" in stop


def test_question_that_lands_exactly_on_the_cap_is_allowed():
    asked = []
    run_questions(GOLDEN, lambda q: (asked.append(q["id"]), fake_result(q, 0.5))[1], Budget(max_usd=1.0))
    assert asked == ["q0", "q1"]                  # 0.5 + 0.5 == 1.0 is within the cap


def test_projection_uses_the_last_questions_cost_so_a_dearer_question_can_still_overshoot():
    costs = iter([0.3, 0.3, 0.5, 0.1, 0.1])
    budget = Budget(max_usd=1.0)
    results, stop = run_questions(GOLDEN, lambda q: fake_result(q, next(costs)), budget)
    # q2 was projected at 0.6 + 0.3 = 0.9 (allowed) but cost 0.5: a known limit of the estimate
    assert len(results) == 3 and budget.spent_usd > 1.0 and stop


def test_budget_allows_reflects_projected_spend():
    b = Budget(max_usd=1.0)
    b.charge(0.7)
    assert b.allows(0.3) and not b.allows(0.31)


def test_run_finishes_normally_under_the_cap():
    results, stop = run_questions(GOLDEN, lambda q: fake_result(q, 0.01), Budget(max_usd=1.0))
    assert len(results) == 5 and stop is None


def test_cached_questions_cost_nothing_against_the_cap():
    results, stop = run_questions(GOLDEN, lambda q: fake_result(q, 0.0), Budget(max_usd=0.01))
    assert len(results) == 5 and stop is None


def test_max_usd_defaults_to_one_dollar(monkeypatch):
    import src.config as config
    monkeypatch.delenv("DRILLLENS_MAX_USD_PER_RUN", raising=False)
    assert config.max_usd_per_run() == 1.00
    monkeypatch.setenv("DRILLLENS_MAX_USD_PER_RUN", "0.25")
    assert config.max_usd_per_run() == 0.25


@pytest.mark.parametrize("bad", ["abc", "0", "-1"])
def test_max_usd_rejects_nonsense(monkeypatch, bad):
    import src.config as config
    monkeypatch.setenv("DRILLLENS_MAX_USD_PER_RUN", bad)
    with pytest.raises(ValueError):
        config.max_usd_per_run()


# --- model defaults -------------------------------------------------------------------------

def test_model_env_defaults(monkeypatch):
    import src.config as config
    for var in ("DRILLLENS_ANSWER_MODEL", "DRILLLENS_EXTRACT_MODEL", "DRILLLENS_JUDGE_MODEL"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)   # ignore a local .env
    c = importlib.reload(config)
    assert c.ANSWER_MODEL == "anthropic/claude-sonnet-5.5"
    assert c.EXTRACT_MODEL == "anthropic/claude-haiku-5.5"
    assert c.JUDGE_MODEL == "anthropic/claude-haiku-5.5"
    monkeypatch.setenv("DRILLLENS_JUDGE_MODEL", "some/other-model")
    assert importlib.reload(config).JUDGE_MODEL == "some/other-model"
    monkeypatch.delenv("DRILLLENS_JUDGE_MODEL")
    importlib.reload(config)


# --- credit errors stop the run cleanly -----------------------------------------------------

class _Res:
    def __init__(self, cost=0.01):
        self.cost_usd = cost


def _status_error(code, message):
    import httpx
    import openai
    req = httpx.Request("POST", "https://example.invalid/chat/completions")
    return openai.APIStatusError(message, response=httpx.Response(code, request=req), body=None)


def _asker(fail_at, error):
    calls = []

    def ask_one(q):
        calls.append(q["id"])
        if q["id"] == fail_at:
            raise error
        return _Res()
    return ask_one, calls


FIVE = [{"id": f"q{i}"} for i in range(1, 6)]


def test_an_http_402_stops_the_run_cleanly_keeps_what_finished_and_does_not_retry():
    ask_one, calls = _asker("q3", _status_error(402, "This request would exceed your available credits"))
    results, stopped = run_questions(FIVE, ask_one, Budget(max_usd=1.0))
    assert len(results) == 2 and calls == ["q1", "q2", "q3"]            # q3 was asked once, then nothing more
    assert "credit" in stopped.lower() and "2/5" in stopped and "q3" in stopped


def test_other_credit_wording_also_stops_the_run():
    ask_one, _ = _asker("q1", _status_error(403, "Insufficient credits, add more"))
    results, stopped = run_questions(FIVE, ask_one, Budget(max_usd=1.0))
    assert results == [] and "credit" in stopped.lower()


def test_an_error_that_is_not_about_credits_still_raises():
    ask_one, _ = _asker("q2", _status_error(500, "upstream exploded"))
    with pytest.raises(Exception, match="upstream exploded"):
        run_questions(FIVE, ask_one, Budget(max_usd=1.0))


def test_a_partial_run_file_is_marked_incomplete_with_how_many_finished():
    from src.eval.run_eval import completion_fields
    assert completion_fields(2, 5, "credit error") == {"incomplete": True, "questions_finished": 2, "questions_total": 5}
    assert completion_fields(5, 5, None) == {"incomplete": False, "questions_finished": 5, "questions_total": 5}
