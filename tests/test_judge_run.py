import pytest
import json

from src.eval.compare import metrics_table
from src.eval.judge import JudgeResult
from src.eval.judge_run import judge_run, summarize
from src.eval.run_eval import Budget


def result(i, refused=False, cited=("SYN-A-1",)):
    return {"id": i, "refused": refused, "cited_report_ids": [] if refused else list(cited),
            "answer_text": "a", "expected_report_ids": [], "retrieved_report_ids": []}


def fake_judge(verdicts, cost=0.001):
    def judge(answer, cited, reports, *, refused=False, cache=None):
        if refused:
            return JudgeResult("no_claims", "refusal")
        from src.llm import Usage
        return JudgeResult(verdicts.pop(0), "r", [], Usage(model="m", cost_usd=cost))
    return judge


def run_of(*results):
    return {"results": list(results), "summary": {"n": len(results)}}


def test_scores_answered_rows_only_and_names_the_unfaithful_ids():
    run = run_of(result("q1"), result("q2", refused=True), result("q3"), result("q4"))
    stopped = judge_run(run, {}, Budget(max_usd=1), judge=fake_judge(["faithful", "unfaithful", "faithful"]))
    s = run["summary"]
    assert stopped is None and abs(s["faithfulness"] - 2 / 3) < 1e-9
    assert s["faithfulness_detail"] == {"n_judged": 3, "n_unfaithful": 1, "unfaithful_ids": ["q3"], "n_no_claims": 1}
    assert run["results"][1]["faithfulness"]["verdict"] == "no_claims"
    assert run["faithfulness_meta"]["model_judged"] is True and run["faithfulness_meta"]["cost_usd"] == pytest.approx(0.003)


def test_all_refusals_gives_no_score():
    run = run_of(result("q1", refused=True))
    judge_run(run, {}, Budget(max_usd=1), judge=fake_judge([]))
    assert run["summary"]["faithfulness"] is None


def test_spend_cap_stops_and_scores_only_what_was_judged():
    run = run_of(result("q1"), result("q2"), result("q3"))
    stopped = judge_run(run, {}, Budget(max_usd=0.0015), judge=fake_judge(["faithful", "faithful", "faithful"]))
    assert stopped and "spend cap" in stopped
    assert run["summary"]["faithfulness_detail"]["n_judged"] == 1 and "faithfulness" not in run["results"][1]


def test_compare_shows_the_faithfulness_column_and_n_a_for_older_runs():
    old = {"summary": {"n": 1, "recall@5": 1.0, "mrr@5": 1.0}, "results": []}
    new = {"summary": {"n": 1, "recall@5": 1.0, "mrr@5": 1.0, "faithfulness": 0.8}, "results": []}
    table = metrics_table([("old", old), ("new", new)])
    assert "faithfulness (model-judged)" in table
    old_row, new_row = [line for line in table.splitlines() if line.startswith(("| old", "| new"))]
    assert "n/a" in old_row and "0.800" in new_row


def test_summarize_ignores_results_without_a_verdict():
    assert summarize([{"id": "q1"}])["faithfulness"] is None
