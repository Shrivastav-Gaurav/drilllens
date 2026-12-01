"""Model-labelling of answers: a stronger model gives its own faithful / unfaithful label.

This is an independent check on the judge, not ground truth: both are models. The labeler model
(DRILLLENS_LABELER_MODEL) must differ from the answer model and the judge model. Like the judge,
it sees the answer and only the reports that answer cites.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

from src.config import ANSWER_MODEL, JUDGE_MODEL, LABELER_MODEL, check_distinct_models
from src.eval.judge import NO_CITATION_REASON, REFUSAL_REASON, RUBRIC, build_prompt
from src.llm import Transport, Usage, structured

# The labeler uses the same rubric string as the judge; only the model differs.
LABEL_SYSTEM = RUBRIC


class LabelOutput(BaseModel):
    label: Literal["faithful", "unfaithful"]
    reason: str = Field(description="One or two sentences naming the claim that decided the label.")


@dataclass
class LabelResult:
    label: str          # "faithful" | "unfaithful" | "no_claims"
    reason: str
    usage: Usage | None = None

    @property
    def cost_usd(self) -> float:
        return self.usage.cost_usd if self.usage else 0.0


def label_prompt(answer_text: str, cited_ids: list[str], reports: dict[str, str]) -> tuple[str, str]:
    return LABEL_SYSTEM, build_prompt(answer_text, cited_ids, reports)[1]


def label_answer(answer_text: str, cited_ids: list[str], reports: dict[str, str], *, refused: bool = False,
                 model: str = LABELER_MODEL, transport: Transport | None = None, **kw) -> LabelResult:
    """Model-label one answer. Refusals and uncited answers are decided in code, without a call."""
    if refused:
        return LabelResult("no_claims", REFUSAL_REASON)
    cited = list(dict.fromkeys(cited_ids))
    if not cited:
        return LabelResult("unfaithful", NO_CITATION_REASON)
    check_distinct_models()
    if model in (ANSWER_MODEL, JUDGE_MODEL):
        raise ValueError(f"labeler model {model} must differ from the answer and judge models")
    system, user = label_prompt(answer_text, cited, reports)
    out, usage = structured(model, system, user, LabelOutput, transport=transport, **kw)
    return LabelResult(out.label, out.reason, usage)
