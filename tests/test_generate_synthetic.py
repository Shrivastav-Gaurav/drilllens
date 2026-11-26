import importlib.util
from pathlib import Path

import pytest

from src.models import Incident, IncidentType, Report, Source

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def gen():
    spec = importlib.util.spec_from_file_location(
        "generate_synthetic", ROOT / "data" / "generate_synthetic.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def corpus(gen):
    return gen.generate(seed=42)


def test_generates_about_150_reports(corpus):
    reports, _, _ = corpus
    assert 140 <= len(reports) <= 160
    assert all(isinstance(r, Report) for r in reports)


def test_every_report_is_labelled_synthetic(corpus):
    reports, _, _ = corpus
    assert all(r.report_id.startswith("SYN-") for r in reports)
    assert all(r.source is Source.synthetic for r in reports)


def test_report_ids_are_unique(corpus):
    reports, _, _ = corpus
    ids = [r.report_id for r in reports]
    assert len(ids) == len(set(ids))


def test_every_incident_points_to_a_real_report(corpus):
    reports, incidents, _ = corpus
    ids = {r.report_id for r in reports}
    assert incidents and all(isinstance(i, Incident) for i in incidents)
    assert all(i.report_id in ids for i in incidents)


def test_incident_depth_lies_inside_its_report(corpus):
    reports, incidents, _ = corpus
    by_id = {r.report_id: r for r in reports}
    for i in incidents:
        r = by_id[i.report_id]
        assert r.depth_from_m <= i.depth_m <= r.depth_to_m


def test_incident_remedy_is_written_into_report_text(corpus):
    reports, incidents, _ = corpus
    by_id = {r.report_id: r for r in reports}
    for i in incidents:
        # first few words of the remedy appear (noise may alter later words)
        head = " ".join(i.remedy.split()[:3]).lower()
        assert head in by_id[i.report_id].text.lower(), i.incident_id


def test_all_incident_types_are_planted(corpus):
    _, incidents, _ = corpus
    assert {i.type for i in incidents} == set(IncidentType)


def test_poisoned_reports_contain_their_marker(corpus):
    reports, _, poisoned = corpus
    by_id = {r.report_id: r for r in reports}
    assert poisoned
    for p in poisoned:
        assert p["marker"] in by_id[p["report_id"]].text


def test_same_seed_gives_identical_output(gen, corpus):
    again = gen.generate(seed=42)
    assert [r.model_dump() for r in again[0]] == [r.model_dump() for r in corpus[0]]


def test_different_seed_changes_text(gen, corpus):
    other = gen.generate(seed=7)
    assert [r.text for r in other[0]] != [r.text for r in corpus[0]]
