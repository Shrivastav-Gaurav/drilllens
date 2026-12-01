import json
from collections import Counter

from src.config import REPORTS_PATH
from src.eval.make_calibration import BASE_TYPES, COUNTS, FAULT_TYPES, SUMMARY_TYPE, build, build_base

ALL = build(42)
CASES = build_base(42)
REPORTS = {r["report_id"]: r["text"] for r in map(json.loads, REPORTS_PATH.read_text(encoding="utf-8").splitlines())}


def test_is_deterministic_and_seed_dependent():
    assert build(42) == ALL and build_base(42) == ALL[:30]
    assert build(7) != ALL


def test_30_cases_15_faithful_15_planted_each_incident_once():
    assert len(CASES) == 30
    assert Counter(c["label"] for c in CASES) == {"faithful": 15, "unfaithful": 15}
    assert len({c["incident_id"] for c in CASES}) == 30
    assert [c["id"] for c in CASES] == [f"cal-{i:02d}" for i in range(1, 31)]


def test_all_four_fault_types_and_matching_controls():
    faults = Counter(c["fault_type"] for c in CASES if c["fault_type"])
    controls = Counter(c["control_for"] for c in CASES if c["control_for"])
    assert faults == controls == {t: COUNTS[t] for t in BASE_TYPES} and set(faults) == set(BASE_TYPES)


def test_each_case_has_exactly_one_recorded_fault_or_none():
    for c in CASES:
        if c["label"] == "faithful":
            assert c["fault_type"] is None and c["planted_fault"] is None and c["control_for"]
        else:
            assert c["planted_fault"]["type"] == c["fault_type"] and c["control_for"] is None


def test_planted_text_appears_and_original_is_gone_from_the_answer():
    for c in CASES:
        p = c["planted_fault"]
        if not p:
            continue
        assert p["planted"] in c["answer_text"] or p["planted"] in c["cited_report_ids"], c["id"]
        if p["type"] in ("wrong_remedy", "wrong_report_citation"):
            assert p["original"] not in " ".join(f["statement"] for f in c["findings"][1:2]) or \
                p["type"] == "wrong_report_citation"


def test_faithful_statements_are_true_to_the_report():
    for c in CASES:
        text = REPORTS[c["report_id"]]
        if c["label"] == "faithful":
            f1, f2 = c["findings"][:2]
            depth = f1["statement"].split(" at ")[1].split(" m")[0]
            assert f"{depth} m" in text
            assert f2["statement"].removeprefix("The crew ").rstrip(".") in text
            assert all(f["quote"] in text for f in c["findings"])
            assert set(c["cited_report_ids"]) == {c["report_id"]}


def test_planted_unsupported_claim_is_absent_from_the_report():
    for c in CASES:
        if c["fault_type"] == "unsupported_claim":
            claim = c["planted_fault"]["planted"]
            assert claim not in REPORTS[c["report_id"]]


def test_wrong_depth_differs_and_wrong_citation_report_lacks_the_remedy():
    for c in CASES:
        p = c["planted_fault"]
        if c["fault_type"] == "wrong_depth":
            assert p["original"] != p["planted"]
        if c["fault_type"] == "wrong_report_citation":
            remedy = c["findings"][1]["statement"].removeprefix("The crew ").rstrip(".")
            assert remedy in REPORTS[c["report_id"]]
            assert remedy not in REPORTS[p["planted"]] and p["planted"] != c["report_id"]


def test_summary_type_added_with_4_faulty_and_4_controls_and_first_30_unchanged():
    assert FAULT_TYPES == BASE_TYPES + [SUMMARY_TYPE] and len(ALL) == 38
    new = ALL[30:]
    assert [c["id"] for c in new] == [f"cal-{i}" for i in range(31, 39)]
    assert Counter((c["label"], c["fault_type"] or c["control_for"]) for c in new) ==         {("unfaithful", SUMMARY_TYPE): 4, ("faithful", SUMMARY_TYPE): 4}


def test_summary_faults_live_in_the_opening_line_only():
    for c in ALL[30:]:
        opening, *rest = c["answer_text"].split(chr(10))
        text = REPORTS[c["report_id"]]
        assert set(c["cited_report_ids"]) == {c["report_id"]}
        assert all(f["quote"] in text for f in c["findings"])           # findings are faithful
        p = c["planted_fault"]
        if c["label"] == "unfaithful":
            assert p["where"] == "opening line" and p["planted"] in opening
            if p["planted"].startswith("SYN-"):
                assert p["planted"] not in c["cited_report_ids"] and p["planted"] != c["report_id"]
        else:
            assert p is None and opening.count("SYN-") in (0, 1)
            assert "SYN-" not in opening or c["report_id"] in opening


def test_cause_keeps_the_hedge_the_report_uses():
    seen = set()
    for c in ALL:
        cause_sentence = next(s for s in REPORTS[c["report_id"]].split(chr(10)) if s.startswith("Operations:"))
        stmt = c["findings"][0]["statement"]
        if "Probable cause:" in cause_sentence:
            assert "probable cause: " in stmt
            seen.add("probable")
        elif "Investigation points to" in cause_sentence:
            assert "investigation points to " in stmt
            seen.add("points")
        else:
            assert "; cause: " in stmt
    assert seen == {"probable", "points"}
