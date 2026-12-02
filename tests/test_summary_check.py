"""The citation check also covers the opening summary. Regression cases are real saved answers."""

import json

import pytest

from src.config import REPORTS_PATH
from src.llm import Usage
from src.query.answer import Finding, LLMAnswer
from src.query.citations import check_citations, summary_problems
from src.query.engine import Hit, answer_question

REPORTS = {r["report_id"]: r["text"] for r in map(json.loads, REPORTS_PATH.read_text(encoding="utf-8").splitlines())}
RUNS = "src/eval/runs/"


def saved(run, qid):
    r = next(x for x in json.load(open(RUNS + run, encoding="utf-8"))["results"] if x["id"] == qid)
    return r["answer_text"].split("\n")[0], r["cited_report_ids"]


def check(summary, cited):
    ans = LLMAnswer(refused=False, summary=summary, confidence="high",
                    findings=[Finding(statement="x", report_ids=[i], quote="q") for i in cited])
    return check_citations(ans, set(REPORTS), set(cited), cited_text=lambda i: REPORTS[i])


HELD = "s2-final-heldout-hybrid-rerank.json"


def test_q44_names_two_reports_it_did_not_cite():
    c = check(*saved(HELD, "q44"))
    assert not c.valid and c.summary_uncited_ids == ["SYN-E-011", "SYN-A-011"]


def test_q48_no_other_problems_in_days_23_to_27_is_a_coverage_claim():
    c = check(*saved(HELD, "q48"))
    assert not c.valid and "no other" in c.summary_coverage


def test_q46_vector_extra_only_one_and_the_others_are_coverage_claims():
    c = check(*saved("s2-final-heldout-vector.json", "q46"))
    assert not c.valid and "only" in c.summary_coverage and "the others" in c.summary_coverage


@pytest.mark.parametrize("qid", ["q32", "q33", "q34", "q35", "q36", "q37", "q38"])
def test_clean_saved_summaries_pass(qid):
    assert check(*saved(HELD, qid)).valid, qid


@pytest.mark.parametrize("qid", ["q31", "q45", "q49", "q50"])
def test_other_judge_flagged_summaries_are_also_flagged_by_code(qid):
    assert not check(*saved(HELD, qid)).valid, qid


def test_a_coverage_phrase_the_cited_report_contains_is_not_flagged():
    cited = {"SYN-A-1": "Only minor losses. No other problems."}
    assert summary_problems("Only minor losses.", ["SYN-A-1"], lambda i: cited[i]) == ([], [])
    assert summary_problems("Only minor losses.", ["SYN-A-1"], lambda i: "text")[1] == ["only"]


def test_a_cited_id_in_the_summary_is_fine_and_refusals_skip_the_summary_check():
    assert summary_problems("In SYN-A-004 losses.", ["SYN-A-004"], lambda i: "x") == ([], [])
    ans = LLMAnswer(refused=True, summary="Only one case, SYN-Z-1, none other.", findings=[], confidence="low")
    assert check_citations(ans, set(), set(), cited_text=lambda i: "").valid


def test_without_cited_text_only_the_id_rule_applies_to_the_summary_pattern_list_is_text_based():
    ids, cov = summary_problems("Losses at 600 m.", ["SYN-A-1"], None)
    assert (ids, cov) == ([], [])


class FakeLLM:
    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def __call__(self, system, user):
        self.prompts.append(user)
        return self.replies.pop(0), Usage(model="fake", cost_usd=0.01)


def reply(summary, cited="SYN-A-004"):
    return LLMAnswer(refused=False, summary=summary, confidence="high",
                     findings=[Finding(statement="x", report_ids=[cited], quote="q")])


def test_engine_retries_when_the_summary_names_an_uncited_report_then_accepts_a_clean_one():
    hits = [Hit(report_id="SYN-A-004", parent_id="p0", text="t", score=1.0),
            Hit(report_id="SYN-B-017", parent_id="p1", text="t", score=0.9)]
    llm = FakeLLM(reply("Also see SYN-B-017."), reply("Losses at 629 m."))
    a = answer_question("q?", retrieve=lambda q: hits, llm=llm, known_ids={"SYN-A-004", "SYN-B-017"},
                        parent_text=lambda pid: "report text")
    assert not a.refused and a.attempts == 2 and a.first_attempt_citations_valid is False
    assert "no finding cites" in llm.prompts[1] and "coverage or completeness" in llm.prompts[1]


def test_engine_refuses_when_both_attempts_make_a_coverage_claim():
    hits = [Hit(report_id="SYN-A-004", parent_id="p0", text="t", score=1.0)]
    llm = FakeLLM(reply("The only case."), reply("Only one case."))
    a = answer_question("q?", retrieve=lambda q: hits, llm=llm, known_ids={"SYN-A-004"},
                        parent_text=lambda pid: "report text")
    assert a.refused and "citation check failed" in a.refusal_reason
