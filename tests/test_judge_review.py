import csv
import json

import pytest

from src import config
from src.eval.judge_review import COLUMNS, pick_review_ids, select_answers, write_csv
from src.eval.labeler import label_answer
from src.llm import Usage

KNOWN = {"SYN-A-1", "SYN-B-2"}


def res(i, refused=False, cited=("SYN-A-1",), expected=("SYN-A-1",), retrieved=("SYN-A-1",), should_refuse=None):
    return {"id": i, "refused": refused, "cited_report_ids": [] if refused else list(cited),
            "expected_report_ids": list(expected), "retrieved_report_ids": list(retrieved),
            "should_refuse": refused if should_refuse is None else should_refuse, "forbidden": [],
            "answer_text": "text", "first_attempt_citations_valid": True}


def run(*results):
    return {"results": list(results)}


def test_selection_keeps_q46_and_every_refused_or_failed_answer():
    held = run(*[res(f"q{i}") for i in range(30, 50)], res("q46", refused=True, should_refuse=False),
               res("q51", refused=True), res("q60", retrieved=("SYN-B-2",)))
    held["results"] = [r for r in held["results"] if r["id"] not in ("q30", "q31", "q32")]  # 21 left
    picked = select_answers(held, None, KNOWN, seed=1)
    ids = [p["result"]["id"] for p in picked]
    assert len(ids) == 15 and len(set(ids)) == 15
    assert {"q46", "q51", "q60"} <= set(ids)


def test_selection_is_seeded_and_tops_up_from_the_tuning_run():
    held = run(*[res(f"h{i}") for i in range(5)], res("q46", refused=True, should_refuse=False))
    tune = run(*[res(f"t{i}") for i in range(20)])
    a = select_answers(held, tune, KNOWN, seed=3)
    assert [p["result"]["id"] for p in a] == [p["result"]["id"] for p in select_answers(held, tune, KNOWN, seed=3)]
    assert sum(p["source_run"] == "tune" for p in a) == 9 and len(a) == 15
    with pytest.raises(ValueError):
        select_answers(held, None, KNOWN)


def row(i, judge, opus):
    return {"id": i, "judge_verdict": judge, "opus_label": opus}


def test_pick_rules_unfaithful_then_disagreement_then_random_and_q46_last():
    rows = [row("a", "faithful", "unfaithful"), row("b", "faithful", "faithful"), row("c", "unfaithful", "faithful"),
            row("d", "faithful", "faithful"), row("e", "faithful", "faithful"),
            row("q46", "no_claims", "no_claims"), row("q46-vector-extra", "faithful", "unfaithful")]
    p = pick_review_ids(rows, seed=1)
    rules = dict(p["picks"])
    assert p["ids"][0] == "a" and rules["a"].startswith("1: opus")
    assert p["ids"][1] == "c" and rules["c"].startswith("1: judge")
    assert p["ids"][-1] == "q46" and len(p["ids"]) == 5 and "q46-vector-extra" not in p["ids"]
    assert all(rules[i].startswith("3") for i in p["ids"][2:4])


def test_pick_uses_disagreement_before_random_and_does_not_pad_unfaithful():
    rows = [row("a", "faithful", "faithful"), row("b", "unfaithful", "faithful"), row("c", "faithful", "faithful"),
            row("d", "faithful", "faithful"), row("q46", "no_claims", "no_claims")]
    p = pick_review_ids(rows)
    assert p["n_opus_unfaithful"] == 0 and dict(p["picks"])["b"].startswith("1: judge")


def test_csv_has_the_requested_columns_in_order_with_empty_my_label(tmp_path):
    assert COLUMNS == ["id", "question", "answer", "cited_report_text", "my_label",
                       "judge_verdict", "opus_label", "opus_reason"]
    rows = [{"id": "q1", "question": "Q, with comma", "answer": "a\nb", "cited_report_text": "t",
             "judge_verdict": "faithful", "opus_label": "faithful", "opus_reason": "r"}]
    write_csv(rows, tmp_path / "x.csv")
    with open(tmp_path / "x.csv", encoding="utf-8-sig", newline="") as f:
        got = list(csv.DictReader(f))
    assert list(got[0]) == COLUMNS and got[0]["my_label"] == "" and got[0]["answer"] == "a\nb"


class Fake:
    def __init__(self):
        self.calls = []

    def __call__(self, model, system, user, schema):
        self.calls.append(model)
        return json.dumps({"label": "unfaithful", "reason": "x"}), Usage(model=model, cost_usd=0.02)


def test_labeler_uses_its_own_model_and_skips_refusals():
    f = Fake()
    r = label_answer("a", ["SYN-A-1"], {"SYN-A-1": "t"}, transport=f, cache=None)
    assert r.label == "unfaithful" and f.calls == [config.LABELER_MODEL] and r.cost_usd == 0.02
    assert label_answer("n", [], {}, refused=True, transport=f, cache=None).label == "no_claims"
    assert len(f.calls) == 1


def test_labeler_must_differ_from_answer_and_judge_models():
    assert config.LABELER_MODEL not in (config.ANSWER_MODEL, config.JUDGE_MODEL)
    with pytest.raises(ValueError):
        label_answer("a", ["SYN-A-1"], {"SYN-A-1": "t"}, model=config.JUDGE_MODEL, transport=Fake(), cache=None)


def test_check_distinct_models_rejects_a_clash(monkeypatch):
    monkeypatch.setattr(config, "LABELER_MODEL", config.ANSWER_MODEL)
    with pytest.raises(ValueError):
        config.check_distinct_models()


def test_rewriting_the_csv_keeps_a_persons_my_label(tmp_path):
    path = tmp_path / "x.csv"
    base = {"question": "q", "answer": "a", "cited_report_text": "t", "judge_verdict": "faithful",
            "opus_label": "faithful", "opus_reason": "r"}
    write_csv([{"id": "q1", **base}, {"id": "q2", **base}], path)
    text = path.read_text(encoding="utf-8-sig").replace("q1,q,a,t,,", "q1,q,a,t,unfaithful,")
    path.write_text(text, encoding="utf-8-sig")
    write_csv([{"id": "q1", **base, "judge_verdict": "unfaithful"}, {"id": "q2", **base}], path)
    with open(path, encoding="utf-8-sig", newline="") as f:
        got = {r["id"]: r for r in csv.DictReader(f)}
    assert got["q1"]["my_label"] == "unfaithful" and got["q1"]["judge_verdict"] == "unfaithful"
    assert got["q2"]["my_label"] == ""
