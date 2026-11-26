"""Typed answer objects."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

CAVEAT = ("Historical context from past (synthetic) well reports for an engineer to judge, "
          "not an operating instruction.")
REFUSAL = "Not enough evidence in the reports to answer this question."


class Finding(BaseModel):
    statement: str = Field(description="One claim, e.g. what happened and what fixed it.")
    report_ids: list[str] = Field(description="report_id values of the reports supporting the claim.")
    quote: str = Field(description="Short verbatim span from the cited report.")


class LLMAnswer(BaseModel):
    """What the answer model must return."""
    refused: bool = Field(description="true when the reports do not contain the answer.")
    summary: str
    findings: list[Finding]
    confidence: Literal["high", "medium", "low"]


class Answer(BaseModel):
    """Final, validated answer returned to callers."""
    question: str
    refused: bool
    summary: str
    findings: list[Finding] = []
    confidence: Literal["high", "medium", "low"] = "low"
    caveat: str = CAVEAT
    retrieved_report_ids: list[str] = []
    refusal_reason: str | None = None
    attempts: int = 0
    first_attempt_citations_valid: bool | None = None
    cost_usd: float = 0.0
    latency_s: float = 0.0
    retrieval_latency_s: float = 0.0
    retrieval_notes: dict = {}

    @property
    def cited_report_ids(self) -> list[str]:
        seen: list[str] = []
        for f in self.findings:
            for rid in f.report_ids:
                if rid not in seen:
                    seen.append(rid)
        return seen
