"""Citation check: code only, no LLM.

Per finding: every cited ID must exist and must have been retrieved, and each finding must cite one.
For the opening summary (no ids of its own) it also checks that:
  - any report id it names is one of the reports the answer cites, and
  - it makes no coverage or completeness claim ("only", "no other", "none", "all of the ...",
    "two failures are recorded") unless the cited reports contain that same phrase.

The coverage check is a pattern list, not a proof: it flags common wording and will miss other
phrasings. Both summary checks are skipped for a refusal.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

from src.query.answer import LLMAnswer

REPORT_ID = re.compile(r"\bSYN-[A-Z0-9]+-\d+\b")
_COUNT = r"(?:one|two|three|four|five|six|seven|eight|nine|ten|\d+)"
COVERAGE_PATTERNS = [re.compile(p, re.IGNORECASE) for p in (
    r"\bonly\b",
    r"\bno other\b",
    r"\bnone\b",
    r"\ball of the\b",
    r"\ball other\b",
    r"\bany other\b",
    r"\bnothing else\b",
    r"\bthe others\b",
    r"\bno (?:further|additional|more)\b",
    r"\bno (?:problems?|incidents?|issues?|events?|influx)\b",
    r"\bthe (?:one|single|sole) (?:prior |previous )?(?:case|incident|event|report)\b",
    r"\bone recorded\b",
    rf"\b{_COUNT}\b(?: [\w\-]+){{0,10}} (?:is|are|was|were) (?:recorded|reported|documented)\b",
)]


@dataclass
class CitationCheck:
    valid: bool
    unknown: list[str] = field(default_factory=list)
    not_retrieved: list[str] = field(default_factory=list)
    uncited: bool = False
    summary_uncited_ids: list[str] = field(default_factory=list)
    summary_coverage: list[str] = field(default_factory=list)

    def explain(self) -> str:
        parts = []
        if self.unknown:
            parts.append(f"these report_ids do not exist: {self.unknown}")
        if self.not_retrieved:
            parts.append(f"these report_ids were not in the provided reports: {self.not_retrieved}")
        if self.uncited:
            parts.append("every finding must cite at least one report_id")
        if self.summary_uncited_ids:
            parts.append(f"the summary names report ids that no finding cites: {self.summary_uncited_ids}")
        if self.summary_coverage:
            parts.append(f"the summary makes coverage or completeness claims the cited reports do not state: "
                         f"{self.summary_coverage}")
        return "; ".join(parts)


def summary_problems(summary: str, cited_ids: list[str],
                     cited_text: Callable[[str], str] | None = None) -> tuple[list[str], list[str]]:
    """(report ids named in `summary` but not cited, coverage phrases the cited text does not contain)."""
    uncited = list(dict.fromkeys(i for i in REPORT_ID.findall(summary) if i not in cited_ids))
    text = " ".join(cited_text(i) for i in cited_ids).lower() if cited_text else ""
    found: list[str] = []
    for pat in COVERAGE_PATTERNS:
        for m in pat.finditer(summary):
            phrase = m.group(0).lower()
            if phrase not in text and phrase not in found:
                found.append(phrase)
    return uncited, found


def check_citations(ans: LLMAnswer, known_ids: set[str], retrieved_ids: set[str],
                    cited_text: Callable[[str], str] | None = None) -> CitationCheck:
    """`cited_text(report_id)` returns the text of a retrieved report; pass it to enable the coverage check."""
    unknown, not_retrieved = [], []
    for f in ans.findings:
        for rid in f.report_ids:
            if rid not in known_ids:
                if rid not in unknown:
                    unknown.append(rid)
            elif rid not in retrieved_ids and rid not in not_retrieved:
                not_retrieved.append(rid)
    uncited = not ans.refused and (not ans.findings or any(not f.report_ids for f in ans.findings))
    s_ids, s_cov = [], []
    if not ans.refused:
        cited = list(dict.fromkeys(i for f in ans.findings for i in f.report_ids))
        s_ids, s_cov = summary_problems(ans.summary, cited, cited_text)
    return CitationCheck(valid=not (unknown or not_retrieved or uncited or s_ids or s_cov),
                         unknown=unknown, not_retrieved=not_retrieved, uncited=uncited,
                         summary_uncited_ids=s_ids, summary_coverage=s_cov)
