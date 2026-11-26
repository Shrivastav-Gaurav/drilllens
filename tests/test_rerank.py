import pytest

from src.query.rerank import CrossEncoderReranker
from src.query.retrieval import Hit


def hit(nid, text):
    return Hit(report_id=nid, parent_id=f"{nid}::p0", text=text, score=0.0, node_id=nid)


class FakeModel:
    """Scores a pair by how many query words appear in the passage."""
    def __init__(self):
        self.pairs = []

    def predict(self, pairs):
        self.pairs.extend(pairs)
        return [sum(w in p.lower() for w in q.lower().split()) for q, p in pairs]


def test_rerank_orders_by_model_score_and_keeps_top_k():
    rr = CrossEncoderReranker(model=FakeModel())
    hits = [hit("a", "nothing here"), hit("b", "kick circulated"), hit("c", "kick")]
    out = rr("kick circulated", hits, top_k=2)
    assert [h.node_id for h in out] == ["b", "c"]
    assert out[0].score == 2


def test_rerank_scores_query_against_child_text():
    m = FakeModel()
    CrossEncoderReranker(model=m)("q", [hit("a", "passage a")], top_k=1)
    assert m.pairs == [("q", "passage a")]


def test_rerank_of_nothing_is_nothing():
    assert CrossEncoderReranker(model=FakeModel())("q", [], top_k=5) == []


@pytest.mark.heavy
def test_real_cross_encoder_prefers_the_relevant_passage():
    pytest.importorskip("sentence_transformers")
    rr = CrossEncoderReranker()
    hits = [hit("a", "Held pre-tour safety meeting and fire drill."),
            hit("b", "Shut in the well and circulated the kick out with the driller's method.")]
    assert rr("how was the kick circulated out", hits, top_k=1)[0].node_id == "b"
