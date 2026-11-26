"""Parent-child chunking: small child passages for matching, larger parents for context."""

from __future__ import annotations

from llama_index.core import Document
from llama_index.core.node_parser import SentenceSplitter
from llama_index.core.schema import TextNode

from src.models import Report

PARENT_CHUNK = 512  # tokens
CHILD_CHUNK = 128
CHILD_OVERLAP = 20


def report_metadata(r: Report) -> dict:
    # Chroma metadata must be flat scalars.
    return {
        "report_id": r.report_id,
        "well": r.well,
        "formation": r.formation,
        "depth_from_m": float(r.depth_from_m),
        "depth_to_m": float(r.depth_to_m),
        "date": r.date.isoformat(),
        "source": r.source.value,
    }


def chunk_reports(
    reports: list[Report],
    parent_size: int = PARENT_CHUNK,
    child_size: int = CHILD_CHUNK,
) -> tuple[list[TextNode], list[TextNode]]:
    parent_split = SentenceSplitter(chunk_size=parent_size, chunk_overlap=0)
    child_split = SentenceSplitter(chunk_size=child_size, chunk_overlap=CHILD_OVERLAP)
    parents: list[TextNode] = []
    children: list[TextNode] = []
    for r in reports:
        meta = report_metadata(r)
        doc = Document(text=r.text, metadata=meta, id_=r.report_id)
        for pi, p in enumerate(parent_split.get_nodes_from_documents([doc])):
            parent = TextNode(id_=f"{r.report_id}::p{pi}", text=p.text, metadata=dict(meta))
            parents.append(parent)
            for ci, chunk in enumerate(child_split.split_text(p.text)):
                children.append(TextNode(
                    id_=f"{parent.node_id}::c{ci}",
                    text=chunk,
                    metadata={**meta, "parent_id": parent.node_id},
                ))
    return parents, children
