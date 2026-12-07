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


def test_rejudging_keeps_the_single_pass_scores_aside():
    from src.eval.judge_run import archive_single_pass
    run = {"results": [{**result("q1"), "faithfulness": {"verdict": "faithful"}}],
           "summary": {"faithfulness": 0.5, "faithfulness_detail": {"n_judged": 2}},
           "faithfulness_meta": {"judge_model": "m", "rubric_id": "abc"}}
    assert archive_single_pass(run)
    assert "faithfulness" not in run["results"][0] and run["results"][0]["faithfulness_single_pass_no_checks"]["verdict"] == "faithful"
    assert run["summary"]["faithfulness_single_pass_no_checks"] == {"faithfulness": 0.5, "detail": {"n_judged": 2}}
    assert run["faithfulness_meta_single_pass_no_checks"]["judge_variant"] == "single_pass_no_checks"
    assert not archive_single_pass(run)          # a second call does not overwrite the archive
    judge_run(run, {}, Budget(max_usd=1), judge=fake_judge(["faithful"]), method="claim_by_claim")
    assert run["faithfulness_meta"]["judge_method"] == "claim_by_claim"
    assert run["summary"]["faithfulness_single_pass_no_checks"]["faithfulness"] == 0.5


def test_judge_run_defaults_to_the_single_pass_judge(monkeypatch):
    from src.eval.judge import judge_answer, judge_answer_single_pass, judge_fn, judge_method
    monkeypatch.delenv("DRILLLENS_JUDGE_METHOD", raising=False)
    assert judge_method() == "single_pass" and judge_fn() is judge_answer_single_pass
    run = run_of(result("q1"))
    judge_run(run, {}, Budget(max_usd=1), judge=fake_judge(["faithful"]))
    assert run["faithfulness_meta"]["judge_method"] == "single_pass"
    assert judge_fn("claim_by_claim") is judge_answer


def test_the_env_variable_selects_the_judge_and_rejects_unknown_values(monkeypatch):
    from src.eval.judge import judge_answer, judge_fn
    monkeypatch.setenv("DRILLLENS_JUDGE_METHOD", "claim_by_claim")
    assert judge_fn() is judge_answer
    run = run_of(result("q1"))
    judge_run(run, {}, Budget(max_usd=1), judge=fake_judge(["faithful"]))
    assert run["faithfulness_meta"]["judge_method"] == "claim_by_claim"
    monkeypatch.setenv("DRILLLENS_JUDGE_METHOD", "nonsense")
    with pytest.raises(ValueError):
        judge_fn()


def test_estimate_calls_follow_the_method():
    from src.eval.judge import ClaimJudgeOutput, JudgeOutput
    from src.eval.judge_run import judge_calls
    run = run_of({**result("q1"), "answer_text": "a"})
    assert judge_calls(run, {"SYN-A-1": "t"}, "single_pass")[0].schema is JudgeOutput
    assert judge_calls(run, {"SYN-A-1": "t"}, "claim_by_claim")[0].schema is ClaimJudgeOutput


def test_default_rejudge_of_an_old_single_pass_run_archives_it_as_no_checks():
    from src.eval.judge_run import archive_prior_scores
    old = {"results": [{**result("q1"), "faithfulness": {"verdict": "unfaithful"}}],
           "summary": {"faithfulness": 0.0, "faithfulness_detail": {}}, "faithfulness_meta": {"judge_model": "m"}}
    assert archive_prior_scores(old, "single_pass")
    assert old["results"][0]["faithfulness_single_pass_no_checks"]["verdict"] == "unfaithful"
    judge_run(old, {}, Budget(max_usd=1), judge=fake_judge(["faithful"]), method="single_pass")
    assert old["faithfulness_meta"]["judge_variant"] == "single_pass_screenfix"
    assert old["faithfulness_meta"]["code_checks"] == ["numeric", "verbatim_quote", "hedge_on_answer_line",
                                                       "objection_types"]


def test_rejudging_a_checked_run_under_the_new_policies_keeps_the_checked_scores():
    run = {"results": [{**result("q1"), "faithfulness": {"verdict": "unfaithful"}}],
           "summary": {"faithfulness": 0.0, "faithfulness_detail": {}},
           "faithfulness_meta": {"judge_method": "single_pass", "judge_variant": "single_pass_checked"}}
    judge_run(run, {}, Budget(max_usd=1), judge=fake_judge(["faithful"]), method="single_pass")
    assert run["results"][0]["faithfulness_single_pass_checked"]["verdict"] == "unfaithful"
    assert run["summary"]["faithfulness_single_pass_checked"]["faithfulness"] == 0.0
    assert run["summary"]["faithfulness"] == 1.0


def test_rescoring_after_the_screen_fix_keeps_the_policies_scores():
    run = {"results": [{**result("q1"), "faithfulness": {"verdict": "unfaithful"}}],
           "summary": {"faithfulness": 0.0, "faithfulness_detail": {}},
           "faithfulness_meta": {"judge_method": "single_pass", "judge_variant": "single_pass_policies"}}
    judge_run(run, {}, Budget(max_usd=1), judge=fake_judge(["faithful"]), method="single_pass")
    assert run["faithfulness_meta"]["judge_variant"] == "single_pass_screenfix"
    assert run["results"][0]["faithfulness_single_pass_policies"]["verdict"] == "unfaithful"
    assert run["summary"]["faithfulness_single_pass_policies"]["faithfulness"] == 0.0
