import pytest
from pydantic import ValidationError

from src.query.answer import Finding, LLMAnswer
from src.query.citations import check_citations

KNOWN = {"SYN-A-004", "SYN-B-017", "SYN-C-029"}
RETRIEVED = {"SYN-A-004", "SYN-B-017"}


def answer(*ids_per_finding, refused=False):
    return LLMAnswer(
        refused=refused,
        summary="s",
        findings=[Finding(statement="x", report_ids=list(ids), quote="q") for ids in ids_per_finding],
        confidence="medium",
    )


def test_citations_to_retrieved_real_reports_pass():
    res = check_citations(answer(["SYN-A-004"], ["SYN-B-017"]), KNOWN, RETRIEVED)
    assert res.valid
    assert res.unknown == [] and res.not_retrieved == []


def test_invented_report_id_fails():
    res = check_citations(answer(["SYN-Z99-9999"]), KNOWN, RETRIEVED)
    assert not res.valid
    assert res.unknown == ["SYN-Z99-9999"]


def test_real_but_not_retrieved_report_fails():
    res = check_citations(answer(["SYN-C-029"]), KNOWN, RETRIEVED)
    assert not res.valid
    assert res.not_retrieved == ["SYN-C-029"]


def test_one_bad_citation_among_good_ones_fails():
    res = check_citations(answer(["SYN-A-004", "SYN-FAKE-1"]), KNOWN, RETRIEVED)
    assert not res.valid


def test_answer_without_any_citation_fails():
    res = check_citations(answer(), KNOWN, RETRIEVED)
    assert not res.valid
    assert res.uncited


def test_finding_with_empty_citation_list_fails():
    res = check_citations(answer(["SYN-A-004"], []), KNOWN, RETRIEVED)
    assert not res.valid
    assert res.uncited


def test_refusal_without_citations_is_valid():
    res = check_citations(answer(refused=True), KNOWN, RETRIEVED)
    assert res.valid


def test_refusal_that_still_cites_a_fake_id_fails():
    res = check_citations(answer(["SYN-FAKE-1"], refused=True), KNOWN, RETRIEVED)
    assert not res.valid


def test_llm_answer_rejects_unknown_confidence():
    with pytest.raises(ValidationError):
        LLMAnswer(refused=False, summary="s", findings=[], confidence="certain")
