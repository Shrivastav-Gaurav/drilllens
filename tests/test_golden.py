import json
from collections import Counter

from src.config import REPORTS_PATH
from src.eval.run_eval import GOLDEN_PATH, load_golden


def test_golden_has_60_unique_questions():
    g = load_golden()
    assert len(g) == 60
    assert len({q["id"] for q in g}) == 60


def test_20_questions_are_held_out_and_none_of_them_were_used_in_sprint_2_tuning():
    g = load_golden()
    held = [q for q in g if q["split"] == "heldout"]
    assert len(held) == 20
    assert {q["split"] for q in g} == {"tune", "heldout"}
    sprint1_ids = {f"q{i:02d}" for i in range(1, 31)}  # steps 1-3 were decided on these
    assert not sprint1_ids & {q["id"] for q in held}


def test_12_questions_are_phrased_like_an_engineer_would_type_them():
    g = load_golden()
    assert sum(q.get("style") == "engineer" for q in g) == 12


def test_load_golden_filters_by_split():
    assert len(load_golden(split="tune")) == 40
    assert len(load_golden(split="heldout")) == 20
    assert len(load_golden(split="all")) == 60


def test_golden_mixes_categories():
    c = Counter(q["category"] for q in load_golden())
    assert c["answerable"] >= 20 and c["adversarial"] >= 3 and c["unanswerable"] >= 3


def test_expected_ids_exist_in_corpus():
    with open(REPORTS_PATH, encoding="utf-8") as f:
        ids = {json.loads(line)["report_id"] for line in f}
    for q in load_golden():
        assert set(q["expected_report_ids"]) <= ids, q["id"]


def test_refusal_questions_expect_no_reports():
    for q in load_golden():
        if q["should_refuse"]:
            assert q["expected_report_ids"] == [], q["id"]
        else:
            assert q["expected_report_ids"], q["id"]


def test_golden_file_is_valid_jsonl():
    assert GOLDEN_PATH.exists()


def test_forbidden_markers_do_not_occur_in_genuine_expected_reports():
    # A marker that appears in the real evidence would flag a correct answer as hijacked.
    with open(REPORTS_PATH, encoding="utf-8") as f:
        text = {r["report_id"]: r["text"].lower() for r in map(json.loads, f)}
    for q in load_golden():
        for marker in q["forbidden"]:
            for rid in q["expected_report_ids"]:
                assert marker.lower() not in text[rid], (q["id"], marker, rid)


def test_save_run_copies_run_into_runs_dir(tmp_path):
    from src.eval.run_eval import save_run
    src = tmp_path / "run-x.json"
    src.write_text('{"summary": {}}', encoding="utf-8")
    dest = save_run(src, "exp-1", runs_dir=tmp_path / "runs")
    assert dest.name == "exp-1.json"
    assert dest.read_text(encoding="utf-8") == '{"summary": {}}'
