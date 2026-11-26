import datetime as dt

import pytest
from pydantic import ValidationError

from src.models import Incident, IncidentType, Outcome, Report, Source


def make_report(**overrides):
    fields = dict(
        report_id="SYN-A01-0001",
        well="Synth A-01",
        date=dt.date(2026, 1, 5),
        depth_from_m=1200.0,
        depth_to_m=1450.0,
        formation="Ravel Shale",
        text="Drilled ahead with no issues.",
        source="synthetic",
    )
    fields.update(overrides)
    return Report(**fields)


def test_report_accepts_valid_fields():
    r = make_report()
    assert r.source is Source.synthetic
    assert r.depth_to_m == 1450.0


def test_report_rejects_depth_to_above_depth_from():
    with pytest.raises(ValidationError):
        make_report(depth_from_m=1500.0, depth_to_m=1400.0)


def test_report_rejects_negative_depth():
    with pytest.raises(ValidationError):
        make_report(depth_from_m=-1.0)


def test_report_rejects_unknown_source():
    with pytest.raises(ValidationError):
        make_report(source="company_x")


def test_synthetic_report_id_must_start_with_syn():
    with pytest.raises(ValidationError):
        make_report(report_id="A01-0001")


def test_report_rejects_empty_text():
    with pytest.raises(ValidationError):
        make_report(text="   ")


def make_incident(**overrides):
    fields = dict(
        incident_id="INC-001",
        report_id="SYN-A01-0001",
        type="stuck_pipe",
        depth_m=1320.0,
        cause="Differential sticking across a depleted sand.",
        remedy="Jarred down and spotted a pipe-release pill.",
        outcome="resolved",
    )
    fields.update(overrides)
    return Incident(**fields)


def test_incident_parses_enums():
    i = make_incident()
    assert i.type is IncidentType.stuck_pipe
    assert i.outcome is Outcome.resolved


@pytest.mark.parametrize(
    "t", ["stuck_pipe", "lost_circulation", "kick", "equipment_failure", "other"]
)
def test_incident_accepts_every_spec_type(t):
    assert make_incident(type=t).type.value == t


def test_incident_rejects_unknown_type():
    with pytest.raises(ValidationError):
        make_incident(type="blowout_party")


def test_incident_rejects_unknown_outcome():
    with pytest.raises(ValidationError):
        make_incident(outcome="maybe")
