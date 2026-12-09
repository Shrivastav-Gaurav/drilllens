from src.eval.compare import metrics_table, question_table

RUN = {"summary": {"n": 1, "recall@5": 1.0, "refusal_accuracy": 1.0, "citation_validity": 1.0,
                   "cost_usd_mean": 0.01, "latency_s_p50": 2.0, "latency_s_p95": 3.0},
       "results": [{"id": "q1", "expected_report_ids": ["B"], "retrieved_report_ids": ["A", "B"],
                    "refused": False}]}


def test_metrics_table_computes_mrr_for_runs_saved_before_the_metric():
    row = metrics_table([("old", RUN)]).splitlines()[-1]
    assert row.startswith("| old | 1 | unknown (not recorded) | - | 1.000 | 0.500 |")


def test_question_table_lists_retrieved_ids_and_scores():
    row = question_table([("old", RUN)], ["q1"]).splitlines()[-1]
    assert row == "| q1 | old | A, B | 1.00 | 0.50 | False |"


import pytest  # noqa: E402

from src.eval.compare import ModelMismatch, check_models  # noqa: E402


def run(answer_model, mode="full"):
    return {"mode": mode, "config": {"answer_model": answer_model}, "summary": {"n": 1}, "results": []}


def test_same_answer_model_compares():
    assert check_models([("a", run("m1")), ("b", run("m1"))]) == []


def test_different_answer_models_are_refused():
    with pytest.raises(ModelMismatch) as e:
        check_models([("a", run("m1")), ("b", run("m2"))])
    assert "m1" in str(e.value) and "m2" in str(e.value) and "--allow-model-mismatch" in str(e.value)


def test_mismatch_allowed_with_flag_returns_a_warning():
    warnings = check_models([("a", run("m1")), ("b", run("m2"))], allow_mismatch=True)
    assert warnings and "m1" in warnings[0]


def test_retrieval_only_runs_are_not_counted_as_using_an_answer_model():
    assert check_models([("a", run("m1")), ("b", run("m2", mode="retrieval-only"))]) == []


def test_run_without_a_recorded_answer_model_counts_as_a_mismatch():
    with pytest.raises(ModelMismatch):
        check_models([("a", run("m1")), ("old", {"config": {}, "summary": {}, "results": []})])


def test_compare_cli_exits_nonzero_on_mismatch(tmp_path, capsys, monkeypatch):
    import json
    import sys
    from src.eval import compare
    for name, m in (("a", "m1"), ("b", "m2")):
        (tmp_path / f"{name}.json").write_text(json.dumps(run(m)), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["compare", str(tmp_path / "a.json"), str(tmp_path / "b.json")])
    with pytest.raises(SystemExit) as e:
        compare.main()
    assert e.value.code == 2
    assert "different answer models" in capsys.readouterr().err
