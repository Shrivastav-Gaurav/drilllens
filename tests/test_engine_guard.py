from src.llm import Usage
from src.query.answer import REFUSAL, Finding, LLMAnswer
from src.query.engine import Hit, answer_question

KNOWN = {"SYN-A-004", "SYN-B-017"}
HITS = [Hit(report_id="SYN-A-004", parent_id="SYN-A-004::p0", text="Losses cured.", score=0.8)]


def reply(*ids, refused=False):
    return LLMAnswer(refused=refused, summary="s",
                     findings=[Finding(statement="x", report_ids=[i], quote="q") for i in ids],
                     confidence="high")


class FakeLLM:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, system, user):
        self.calls.append(user)
        return self.replies.pop(0), Usage(model="fake", cost_usd=0.01, latency_s=0.1)


def run(llm, hits=HITS):
    return answer_question("q?", retrieve=lambda q: hits, llm=llm,
                           known_ids=KNOWN, parent_text=lambda pid: "parent text")


def test_valid_first_answer_is_returned():
    llm = FakeLLM(reply("SYN-A-004"))
    a = run(llm)
    assert not a.refused
    assert a.cited_report_ids == ["SYN-A-004"]
    assert a.attempts == 1 and a.first_attempt_citations_valid


def test_invalid_citation_is_retried_once_then_accepted():
    llm = FakeLLM(reply("SYN-Z99-9999"), reply("SYN-A-004"))
    a = run(llm)
    assert not a.refused
    assert a.attempts == 2
    assert a.first_attempt_citations_valid is False
    assert "SYN-Z99-9999" in llm.calls[1]  # retry prompt names the bad id


def test_invalid_twice_becomes_refusal():
    llm = FakeLLM(reply("SYN-Z99-9999"), reply("SYN-B-017"))  # B-017 real but not retrieved
    a = run(llm)
    assert a.refused
    assert a.summary == REFUSAL
    assert a.findings == []
    assert a.refusal_reason


def test_no_retrieved_evidence_refuses_without_calling_llm():
    llm = FakeLLM()
    a = run(llm, hits=[])
    assert a.refused and llm.calls == []


def test_model_refusal_is_passed_through():
    a = run(FakeLLM(reply(refused=True)))
    assert a.refused and a.summary == REFUSAL


def test_cost_and_latency_accumulate_over_attempts():
    a = run(FakeLLM(reply("SYN-Z99-9999"), reply("SYN-A-004")))
    assert abs(a.cost_usd - 0.02) < 1e-9


def test_report_text_reaches_llm_inside_delimiters():
    llm = FakeLLM(reply("SYN-A-004"))
    run(llm)
    assert '<report id="SYN-A-004">' in llm.calls[0]


def test_retrieval_object_cost_and_notes_flow_into_answer():
    from src.query.retrieval import Retrieval
    r = Retrieval(hits=HITS, cost_usd=0.005, latency_s=0.2, notes={"filters": {"well": "W"}})
    a = answer_question("q?", retrieve=lambda q: r, llm=FakeLLM(reply("SYN-A-004")),
                        known_ids=KNOWN, parent_text=lambda pid: "p")
    assert a.retrieved_report_ids == ["SYN-A-004"]
    assert abs(a.cost_usd - 0.015) < 1e-9
    assert a.retrieval_notes == {"filters": {"well": "W"}}
