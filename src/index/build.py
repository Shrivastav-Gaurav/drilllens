"""Chunk the synthetic reports and index child chunks into ChromaDB via LlamaIndex.

Usage:  python -m src.index.build
"""

from __future__ import annotations

import json
import shutil

import chromadb
from llama_index.core import StorageContext, VectorStoreIndex
from llama_index.embeddings.huggingface import HuggingFaceEmbedding
from llama_index.vector_stores.chroma import ChromaVectorStore

from src.config import CHROMA_DIR, COLLECTION, EMBED_MODEL, PARENTS_PATH, REPORTS_PATH, STORAGE_DIR
from src.ingest.chunking import chunk_reports
from src.models import Report


def load_reports(path=REPORTS_PATH) -> list[Report]:
    with open(path, encoding="utf-8") as f:
        return [Report.model_validate_json(line) for line in f if line.strip()]


def embed_model() -> HuggingFaceEmbedding:
    return HuggingFaceEmbedding(model_name=EMBED_MODEL)


def vector_store(reset: bool = False) -> ChromaVectorStore:
    if reset and CHROMA_DIR.exists():
        shutil.rmtree(CHROMA_DIR)
    db = chromadb.PersistentClient(path=str(CHROMA_DIR))
    return ChromaVectorStore(chroma_collection=db.get_or_create_collection(COLLECTION))


def build() -> None:
    reports = load_reports()
    parents, children = chunk_reports(reports)
    STORAGE_DIR.mkdir(exist_ok=True)
    store = vector_store(reset=True)
    VectorStoreIndex(
        children,
        storage_context=StorageContext.from_defaults(vector_store=store),
        embed_model=embed_model(),
        show_progress=True,
    )
    PARENTS_PATH.write_text(
        json.dumps({p.node_id: {"text": p.text, "metadata": p.metadata} for p in parents}, indent=1),
        encoding="utf-8",
    )
    print(f"indexed {len(children)} child chunks from {len(parents)} parents "
          f"({len(reports)} reports) into {CHROMA_DIR}")


if __name__ == "__main__":
    build()
