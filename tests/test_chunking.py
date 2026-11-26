import datetime as dt

from src.ingest.chunking import chunk_reports
from src.models import Report


def long_report(rid="SYN-A-001"):
    text = " ".join(f"Sentence {n} about drilling ahead with steady parameters." for n in range(120))
    return Report(report_id=rid, well="Synth A-01", date=dt.date(2025, 2, 3),
                  depth_from_m=300, depth_to_m=400, formation="Brann Claystone",
                  text=text, source="synthetic")


def test_children_link_to_existing_parents():
    parents, children = chunk_reports([long_report()])
    parent_ids = {p.node_id for p in parents}
    assert children
    assert all(c.metadata["parent_id"] in parent_ids for c in children)


def test_long_report_yields_more_children_than_parents():
    parents, children = chunk_reports([long_report()])
    assert len(children) > len(parents) >= 1


def test_chunks_carry_report_metadata():
    parents, children = chunk_reports([long_report()])
    for node in parents + children:
        m = node.metadata
        assert m["report_id"] == "SYN-A-001"
        assert m["well"] == "Synth A-01"
        assert m["formation"] == "Brann Claystone"
        assert m["depth_from_m"] == 300.0 and m["depth_to_m"] == 400.0
        assert m["date"] == "2025-02-03"


def test_children_of_different_reports_do_not_mix():
    parents, children = chunk_reports([long_report("SYN-A-001"), long_report("SYN-A-002")])
    parent_report = {p.node_id: p.metadata["report_id"] for p in parents}
    for c in children:
        assert parent_report[c.metadata["parent_id"]] == c.metadata["report_id"]
