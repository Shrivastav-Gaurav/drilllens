import json
from collections import Counter

from src.config import REPORTS_PATH
from src.eval.run_eval import GOLDEN_PATH, load_golden


def test_golden_has_30_unique_questions():
    g = load_golden()
    assert len(g) == 30
    assert len({q["id"] for q in g}) == 30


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
