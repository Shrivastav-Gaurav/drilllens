"""Guards against comparing runs from different answer models, and against drawing from the wrong run. Offline."""
import json
import sys

import pytest

from src.eval import compare
from src.eval.blind_check import check_runs_for_draw
from src.eval.run_eval import RUNS_DIR, require_answer_model

SONNET, HAIKU = "anthropic/claude-sonnet-5.5", "anthropic/claude-haiku-5.5"


def run(answer_model, judge_variant=None, judge_model=None, **extra):
    d = {"mode": "full", "config": {"answer_model": answer_model}, "summary": {"n": 1, "faithfulness": 0.5, "mrr@5": 0.5},
         "results": [], **extra}
    if judge_variant:
        d["faithfulness_meta"] = {"judge_variant": judge_variant, "judge_model": judge_model or HAIKU}
    return d


def write(tmp_path, name, d):
    p = tmp_path / f"{name}.json"
    p.write_text(json.dumps(d), encoding="utf-8")
    return str(p)


def main_output(monkeypatch, capsys, *paths, allow=False):
    monkeypatch.setattr(sys, "argv", ["compare", *paths] + (["--allow-model-mismatch"] if allow else []))
    try:
        compare.main()
        code = 0
    except SystemExit as e:
        code = e.code
    out = capsys.readouterr()
    return code, out.out, out.err


def test_the_table_shows_each_runs_answer_model_and_judge(tmp_path, monkeypatch, capsys):
    a = write(tmp_path, "a", run(SONNET, "single_pass_screenfix"))
    code, out, _ = main_output(monkeypatch, capsys, a)
    assert code == 0 and "answer model" in out and "claude-sonnet-5.5" in out and "single_pass_screenfix" in out


def test_mixed_answer_models_are_refused_by_default(tmp_path, monkeypatch, capsys):
    a, b = write(tmp_path, "a", run(SONNET)), write(tmp_path, "b", run(HAIKU))
    code, out, err = main_output(monkeypatch, capsys, a, b)
    assert code == 2 and out == "" and "different answer models" in err


def test_allowed_mixed_models_carry_the_warning_in_the_output_above_the_table(tmp_path, monkeypatch, capsys):
    a, b = write(tmp_path, "a", run(SONNET)), write(tmp_path, "b", run(HAIKU))
    code, out, _ = main_output(monkeypatch, capsys, a, b, allow=True)
    assert code == 0 and out.index("WARNING") < out.index("| Run |") and "different answer models" in out


def test_mixed_judge_variants_in_one_table_carry_a_warning(tmp_path, monkeypatch, capsys):
    a = write(tmp_path, "a", run(SONNET, "single_pass_screenfix"))
    b = write(tmp_path, "b", run(SONNET, "single_pass_checked"))
    code, out, _ = main_output(monkeypatch, capsys, a, b)
    assert code == 0 and out.index("WARNING") < out.index("| Run |") and "judge" in out.split("| Run |")[0].lower()


def test_run_eval_aborts_before_any_call_when_the_answer_model_is_not_the_required_one(capsys):
    require_answer_model(None, HAIKU)                      # nothing required: fine
    require_answer_model(SONNET, SONNET)
    with pytest.raises(SystemExit) as e:
        require_answer_model(SONNET, HAIKU)
    assert e.value.code == 2 and HAIKU in capsys.readouterr().err


def test_the_haiku_run_is_kept_and_marked_unjudged_with_a_different_answer_model():
    d = json.loads((RUNS_DIR / "s3-tune40-hybrid-rerank-haiku-answers.json").read_text(encoding="utf-8"))
    assert d["config"]["answer_model"] == HAIKU and "faithfulness" not in d["summary"]
    assert "unjudged, different answer model" in d["status"] and len(d["results"]) == 40


def test_the_blind_draw_refuses_the_marked_haiku_run_and_mixed_models():
    haiku = json.loads((RUNS_DIR / "s3-tune40-hybrid-rerank-haiku-answers.json").read_text(encoding="utf-8"))
    with pytest.raises(ValueError, match="different answer model"):
        check_runs_for_draw([haiku])
    with pytest.raises(ValueError, match="different answer model"):
        check_runs_for_draw([run(SONNET), run(HAIKU)])
    with pytest.raises(ValueError, match="marked"):
        check_runs_for_draw([run(SONNET, status="unjudged, different answer model")])
    check_runs_for_draw([run(SONNET), run(SONNET)])


def test_judge_run_records_the_answer_model_and_warns_when_the_judge_is_the_answer_model():
    from src.eval.judge_run import judge_meta_warnings
    assert judge_meta_warnings(HAIKU, HAIKU) and not judge_meta_warnings(SONNET, HAIKU)


def test_an_incomplete_run_carries_a_warning_in_the_table_output(tmp_path, monkeypatch, capsys):
    a = write(tmp_path, "a", run(SONNET, incomplete=True, questions_finished=10, questions_total=40))
    code, out, _ = main_output(monkeypatch, capsys, a)
    assert code == 0 and "WARNING" in out and "incomplete" in out and "10 of 40" in out
    assert out.index("WARNING") < out.index("| Run |")
