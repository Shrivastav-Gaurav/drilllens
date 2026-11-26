"""Open cross-encoder re-ranker, run locally on CPU."""

from __future__ import annotations

from dataclasses import replace

from src.config import RERANK_MODEL
from src.query.retrieval import Hit


class CrossEncoderReranker:
    def __init__(self, model_name: str = RERANK_MODEL, model=None):
        self.model_name = model_name
        self._model = model  # anything with .predict(list[(query, passage)]) -> scores

    @property
    def model(self):
        if self._model is None:
            from sentence_transformers import CrossEncoder  # heavy import, only when used
            self._model = CrossEncoder(self.model_name, device="cpu")
        return self._model

    def __call__(self, question: str, hits: list[Hit], top_k: int) -> list[Hit]:
        if not hits:
            return []
        scores = self.model.predict([(question, h.text) for h in hits])
        ranked = sorted(zip(hits, scores), key=lambda p: -float(p[1]))
        return [replace(h, score=float(s)) for h, s in ranked[:top_k]]
