import pytest

from src.query.engine import Hit
from src.query.retrieval import PRESETS, BM25Index, RetrievalConfig, rrf, run_retrieval, tokenize


def test_tokenize_lowercases_and_drops_punctuation_and_stopwords():
    assert tokenize("What fixed the Lost Returns at 2,400 m? H2S!") == [
        "fixed", "lost", "returns", "2", "400", "m", "h2s"]


def test_rrf_rewards_items_ranked_high_in_several_lists():
    assert rrf([["a", "b", "c"], ["c", "a"]], k=60) == ["a", "c", "b"]


def test_rrf_keeps_items_found_by_only_one_list():
    assert set(rrf([["a"], ["b"]])) == {"a", "b"}


DOCS = [
    ("n1", "circulated out the kick with the driller's method", {"well": "W1"}),
    ("n2", "pumped LCM pill for lost circulation", {"well": "W2"}),
    ("n3", "routine drilling ahead, steady parameters", {"well": "W1"}),
]


def test_bm25_ranks_exact_phrase_match_first():
    idx = BM25Index(DOCS)
    assert idx.search("driller's method", n=3)[0][0] == "n1"


def test_bm25_returns_only_docs_sharing_a_term():
    ids = [i for i, _ in BM25Index(DOCS).search("LCM pill", n=3)]
    assert ids == ["n2"]


def test_bm25_applies_metadata_predicate_before_scoring():
    ids = [i for i, _ in BM25Index(DOCS).search("kick", n=3, keep=lambda m: m["well"] == "W2")]
    assert ids == []


def hit(nid, rid=None):
    rid = rid or nid.split("::")[0]
    return Hit(report_id=rid, parent_id=f"{rid}::p0", text=nid, score=1.0, node_id=nid)


class Fake:
    def __init__(self, hits):
        self.hits, self.calls = hits, []

    def __call__(self, q, n, filters=None):
        self.calls.append((q, n, filters))
        return self.hits[:n]


def test_vector_preset_uses_only_vector_search():
    vec, bm = Fake([hit(f"R{i}") for i in range(10)]), Fake([])
    out = run_retrieval("q", PRESETS["vector"], vector=vec, bm25=bm)
    assert [h.node_id for h in out.hits] == ["R0", "R1", "R2", "R3", "R4"]
    assert bm.calls == []


def test_hybrid_fuses_vector_and_bm25_candidates():
    vec = Fake([hit("A"), hit("B"), hit("C")])
    bm = Fake([hit("D"), hit("A")])
    cfg = RetrievalConfig(name="t", hybrid=True, top_k=3, candidates=20)
    out = run_retrieval("q", cfg, vector=vec, bm25=bm)
    assert out.hits[0].node_id == "A"          # found by both lists
    assert len(out.hits) == 3
    assert vec.calls[0][1] == 20 and bm.calls[0][1] == 20


def test_rerank_sees_candidates_and_keeps_top_k():
    vec = Fake([hit(f"R{i}") for i in range(30)])
    seen = {}

    def reranker(q, hits, top_k):
        seen["n"] = len(hits)
        return list(reversed(hits))[:top_k]

    cfg = RetrievalConfig(name="t", rerank=True, top_k=5, candidates=20)
    out = run_retrieval("q", cfg, vector=vec, bm25=Fake([]), reranker=reranker)
    assert seen["n"] == 20
    assert [h.node_id for h in out.hits] == ["R19", "R18", "R17", "R16", "R15"]


def test_rerank_without_a_reranker_is_a_config_error():
    with pytest.raises(ValueError):
        run_retrieval("q", RetrievalConfig(name="t", rerank=True), vector=Fake([]), bm25=Fake([]))
