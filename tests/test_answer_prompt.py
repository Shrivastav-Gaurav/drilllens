from src.query.engine import SYSTEM


def test_the_prompt_forbids_uncited_ids_and_coverage_claims_in_the_opening_summary():
    low = SYSTEM.lower()
    assert "includes the opening" in low and "do not name a report id in the summary" in low
    assert "coverage or completeness claims" in low and "say what the cited reports show and stop" in low
