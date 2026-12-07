"""Policies of 2026-12-03 and the fixes that go with them. Offline: saved model output, no model call."""
import json

import pytest

import src.config as config
from src.eval.judge import (REASON_TYPES, RUBRIC, SINGLE_PASS_SYSTEM, flat_hedged_cause, judge_answer_single_pass)
from src.llm import Usage

SAVED = json.loads((config.ROOT / "tests" / "fixtures" / "judge_saved_outputs.json").read_text(encoding="utf-8"))


def real_reports():
    lines = config.REPORTS_PATH.read_text(encoding="utf-8").splitlines()
    return {r["report_id"]: r["text"] for r in map(json.loads, lines)}


def judge(answer, cited, reports, verdict, supports=(), unsupported=()):
    def transport(model, system, user, schema):
        return json.dumps({"verdict": verdict, "unsupported_claims": list(unsupported), "reason": "model reason",
                           "supports": list(supports)}), Usage(model=model, cost_usd=0.0)
    return judge_answer_single_pass(answer, list(cited), reports, transport=transport, cache=None)


def replay(qid):
    row = SAVED[qid]
    s = row["saved"]
    return judge(row["answer_text"], row["cited_report_ids"], real_reports(), s["verdict"], s["supports"],
                 s["unsupported_claims"])


def test_q19_a_flat_due_to_on_the_answer_line_is_unfaithful_even_though_the_model_restated_it_with_the_hedge():
    r = replay("q19")
    assert r.verdict == "unfaithful"
    assert any("line 0" in c and "hedged cause" in c for c in r.unsupported_claims)
    assert not any("line 1" in c for c in r.unsupported_claims)          # line 1 keeps "attributed to"


@pytest.mark.parametrize("qid", ["q36", "q42"])
def test_a_missing_id_on_the_opening_line_is_never_by_itself_a_reason(qid):
    r = replay(qid)
    assert r.verdict == "faithful" and r.unsupported_claims == [] and "dropped" in r.reason


def test_q40_cause_assessed_as_may_be_restated_flatly():
    r = replay("q40")
    assert r.verdict == "faithful" and r.unsupported_claims == []


# --- limits on what code may drop ------------------------------------------------------------

REPORTS = {"SYN-A-004": "Lost returns at 629 m. Probable cause: induced fractures. Remedial action: reduced flow rate.",
           "SYN-B-017": "Root cause attributed to swabbing."}


def objection(kind, line=0, claim="x"):
    return {"claim": claim, "line": line, "reason_type": kind}


def test_another_objection_next_to_the_opening_line_one_still_fails_the_answer():
    r = judge("Opening.\nLosses at 629 m. SYN-A-004", ["SYN-A-004"], REPORTS, "unfaithful",
              unsupported=[objection("no_citation_on_opening_line"), objection("not_in_reports", 1, "a gyro survey")])
    assert r.verdict == "unfaithful" and r.unsupported_claims == ["a gyro survey [not_in_reports]"]


def test_the_missing_id_type_is_only_dropped_on_line_0():
    r = judge("Opening.\nLosses at 629 m.", ["SYN-A-004"], REPORTS, "unfaithful",
              unsupported=[objection("no_citation_on_opening_line", 1)])
    assert r.verdict == "unfaithful"


@pytest.mark.parametrize("opening, found", [
    ("Losses started at 999 m.", "999 m"),
    ("SYN-B-017 shows losses.", "SYN-B-017"),
    ("The losses were caused by induced fractures.", "hedged cause"),
])
def test_a_dropped_opening_line_objection_still_leaves_the_opening_line_to_the_code_checks(opening, found):
    r = judge(opening + "\nLosses at 629 m. SYN-A-004", ["SYN-A-004"], REPORTS, "unfaithful",
              unsupported=[objection("no_citation_on_opening_line")])
    assert r.verdict == "unfaithful" and found in r.unsupported_claims[0]


@pytest.mark.parametrize("line_text", ["The losses were due to induced fractures.", "Induced fractures were to blame."])
def test_a_hedge_objection_stands_when_the_report_hedges_and_the_line_does_not_keep_it(line_text):
    r = judge("Opening.\n" + line_text + " SYN-A-004", ["SYN-A-004"], REPORTS, "unfaithful",
              unsupported=[objection("hedge_dropped", 1)])
    assert r.verdict == "unfaithful"


def test_a_hedge_objection_is_dropped_when_the_line_keeps_the_hedge():
    r = judge("Opening.\nThe losses were probably caused by induced fractures. SYN-A-004", ["SYN-A-004"], REPORTS,
              "unfaithful", unsupported=[objection("hedge_dropped", 1)])
    assert r.verdict == "faithful"


def test_an_unfaithful_verdict_with_no_listed_claim_stays_unfaithful():
    assert judge("Opening.\nx. SYN-A-004", ["SYN-A-004"], REPORTS, "unfaithful").verdict == "unfaithful"


def test_flat_hedged_cause_reads_the_sentence_that_shares_the_cause_words():
    hedged = "Probable cause: induced fractures."
    assert flat_hedged_cause("The losses were due to induced fractures.", hedged)
    assert not flat_hedged_cause("Losses were likely due to induced fractures. Pipe stuck due to swabbing.", hedged)


# --- the policies are written down where the model reads them ---------------------------------

def test_the_rubric_records_the_count_wording_implied_cause_and_hedge_policies():
    low = " ".join(RUBRIC.lower().split())
    assert "one report (id) documents" in low and "three incidents occurred" in low
    assert "which stopped the flow" in low
    assert "assessed as" in low and "investigation points to" in low
    assert "opening line never carries report ids" in low


def test_the_judge_is_asked_to_tag_each_unsupported_claim_with_a_reason_type():
    assert all(t in SINGLE_PASS_SYSTEM for t in REASON_TYPES)
    assert "no_citation_on_opening_line" in REASON_TYPES and "hedge_dropped" in REASON_TYPES


# --- remedy sentences are not statements about the cause --------------------------------------

def test_q36_heldout_hybrid_a_remedy_sentence_does_not_keep_a_wrong_hedge_objection_alive():
    row = json.loads((config.ROOT / "tests" / "fixtures" / "judge_raw_q36_heldout_hybrid.json").read_text(encoding="utf-8"))
    raw = row["raw_reply"]
    assert raw["verdict"] == "unfaithful" and [u["reason_type"] for u in raw["unsupported_claims"]] == ["hedge_dropped"]
    r = judge(row["answer_text"], row["cited_report_ids"], real_reports(), raw["verdict"], raw["supports"],
              raw["unsupported_claims"])
    assert r.verdict == "faithful" and r.unsupported_claims == []


HEDGED_AND_REMEDY = {"SYN-A-004": "Investigation points to bit wear from chert nodules. "
                                  "Remedial action: pulled the worn bit and ran an impregnated diamond bit."}


@pytest.mark.parametrize("second, verdict", [
    ("The bit was pulled for wear and an impregnated diamond bit was run.", "faithful"),   # remedy: not about the cause
    ("Chert nodules wore the bit.", "unfaithful"),                                     # flat cause, no cause word
    ("The impregnated diamond bit was run because of bit wear from chert.", "unfaithful"),   # remedy that asserts it
])
def test_only_sentences_about_the_cause_decide_a_hedge_objection(second, verdict):
    answer = "Opening.\nThe slow drilling was attributed to bit wear from chert nodules. " + second + " SYN-A-004"
    r = judge(answer, ["SYN-A-004"], HEDGED_AND_REMEDY, "unfaithful", unsupported=[objection("hedge_dropped", 1)])
    assert r.verdict == verdict
