"""Typed records shared by ingest, query and eval."""

from __future__ import annotations

import datetime as dt
from enum import Enum

from pydantic import BaseModel, Field, field_validator, model_validator


class Source(str, Enum):
    volve = "volve"
    synthetic = "synthetic"


class IncidentType(str, Enum):
    stuck_pipe = "stuck_pipe"
    lost_circulation = "lost_circulation"
    kick = "kick"
    equipment_failure = "equipment_failure"
    other = "other"


class Outcome(str, Enum):
    resolved = "resolved"
    partial = "partial"
    unresolved = "unresolved"


class Report(BaseModel):
    report_id: str = Field(min_length=1)
    well: str = Field(min_length=1)
    date: dt.date
    depth_from_m: float = Field(ge=0)
    depth_to_m: float = Field(ge=0)
    formation: str = Field(min_length=1)
    text: str
    source: Source

    @field_validator("text")
    @classmethod
    def text_not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("report text is empty")
        return v

    @model_validator(mode="after")
    def check_consistency(self) -> "Report":
        if self.depth_to_m < self.depth_from_m:
            raise ValueError("depth_to_m must be >= depth_from_m")
        if self.source is Source.synthetic and not self.report_id.startswith("SYN-"):
            raise ValueError("synthetic report_id must start with 'SYN-'")
        return self


class Incident(BaseModel):
    incident_id: str = Field(min_length=1)
    report_id: str = Field(min_length=1)
    type: IncidentType
    depth_m: float = Field(ge=0)
    cause: str
    remedy: str
    outcome: Outcome
