"""Citation check: code only, no LLM. Every cited ID must exist and must have been retrieved."""

from __future__ import annotations

from dataclasses import dataclass, field

from src.query.answer import LLMAnswer


@dataclass
class CitationCheck:
    valid: bool
    unknown: list[str] = field(default_factory=list)
    not_retrieved: list[str] = field(default_factory=list)
    uncited: bool = False

    def explain(self) -> str:
        parts = []
        if self.unknown:
            parts.append(f"these report_ids do not exist: {self.unknown}")
        if self.not_retrieved:
            parts.append(f"these report_ids were not in the provided reports: {self.not_retrieved}")
        if self.uncited:
            parts.append("every finding must cite at least one report_id")
        return "; ".join(parts)


def check_citations(ans: LLMAnswer, known_ids: set[str], retrieved_ids: set[str]) -> CitationCheck:
    unknown, not_retrieved = [], []
    for f in ans.findings:
        for rid in f.report_ids:
            if rid not in known_ids:
                if rid not in unknown:
                    unknown.append(rid)
            elif rid not in retrieved_ids and rid not in not_retrieved:
                not_retrieved.append(rid)
    uncited = not ans.refused and (not ans.findings or any(not f.report_ids for f in ans.findings))
    return CitationCheck(valid=not (unknown or not_retrieved or uncited),
                         unknown=unknown, not_retrieved=not_retrieved, uncited=uncited)
