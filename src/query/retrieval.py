"""Retrieval stages: vector, BM25, reciprocal rank fusion, re-ranking.

Each stage is switched on by RetrievalConfig so an eval run changes one variable at a time.
Search backends are passed in as callables, so the orchestration is testable with fakes.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Callable

from rank_bm25 import BM25Okapi

STOPWORDS = frozenset("""a an the of and or in on at to for with by from is was were be been what how which
who when where why did does do we our us this that it its as are has have had any ever there
than then into after before while about""".split())
_TOKEN = re.compile(r"[a-z0-9]+")


@dataclass
class Hit:
    report_id: str
    parent_id: str
    text: str
    score: float
    node_id: str = ""


@dataclass(frozen=True)
class RetrievalConfig:
    name: str
    hybrid: bool = False      # BM25 + vector, fused with RRF
    rerank: bool = False      # cross-encoder over the candidates, keep top_k
    filters: bool = False     # small model parses well/formation/depth, applied before search
    top_k: int = 5
    candidates: int = 20      # per-retriever depth when fusing or re-ranking


PRESETS = {
    "vector": RetrievalConfig(name="vector"),
    "hybrid": RetrievalConfig(name="hybrid", hybrid=True),
    "hybrid_rerank": RetrievalConfig(name="hybrid_rerank", hybrid=True, rerank=True),
    "hybrid_rerank_filters": RetrievalConfig(name="hybrid_rerank_filters", hybrid=True, rerank=True,
                                             filters=True),
}


@dataclass
class Retrieval:
    hits: list[Hit]
    cost_usd: float = 0.0
    latency_s: float = 0.0
    notes: dict = field(default_factory=dict)


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in STOPWORDS]


def rrf(rankings: list[list[str]], k: int = 60) -> list[str]:
    """Reciprocal rank fusion: score(d) = sum over lists of 1 / (k + rank)."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(scores, key=lambda i: -scores[i])


class BM25Index:
    def __init__(self, docs: list[tuple[str, str, dict]]):
        self.ids = [d[0] for d in docs]
        self.meta = [d[2] for d in docs]
        self.bm25 = BM25Okapi([tokenize(d[1]) for d in docs])

    def search(self, query: str, n: int, keep: Callable[[dict], bool] | None = None) -> list[tuple[str, float]]:
        scores = self.bm25.get_scores(tokenize(query))
        ranked = sorted(range(len(self.ids)), key=lambda i: -scores[i])
        out = [(self.ids[i], float(scores[i])) for i in ranked
               if scores[i] > 0 and (keep is None or keep(self.meta[i]))]
        return out[:n]


SearchFn = Callable[..., list[Hit]]            # (question, n, filters=None) -> hits
RerankFn = Callable[[str, list[Hit], int], list[Hit]]
ParseFn = Callable[[str], tuple]                # question -> (Filters, Usage)


def run_retrieval(question: str, cfg: RetrievalConfig, vector: SearchFn, bm25: SearchFn,
                  reranker: RerankFn | None = None, parse_filters: ParseFn | None = None) -> Retrieval:
    if cfg.rerank and reranker is None:
        raise ValueError(f"config {cfg.name!r} needs a reranker")
    if cfg.filters and parse_filters is None:
        raise ValueError(f"config {cfg.name!r} needs a filter parser")
    t0 = time.perf_counter()
    depth = cfg.candidates if (cfg.hybrid or cfg.rerank) else cfg.top_k
    flt, cost, notes = None, 0.0, {}
    if cfg.filters:
        flt, usage = parse_filters(question)
        cost += usage.cost_usd
        notes["filters"] = flt.as_dict()
        if flt.is_empty():
            flt = None

    if cfg.hybrid:
        vec, kw = vector(question, depth, flt), bm25(question, depth, flt)
        by_id = {h.node_id: h for h in vec + kw}
        hits = [by_id[i] for i in rrf([[h.node_id for h in vec], [h.node_id for h in kw]])]
    else:
        hits = vector(question, depth, flt)

    hits = hits[:depth]
    hits = reranker(question, hits, cfg.top_k) if cfg.rerank else hits[:cfg.top_k]
    return Retrieval(hits=hits, cost_usd=cost, latency_s=time.perf_counter() - t0, notes=notes)
