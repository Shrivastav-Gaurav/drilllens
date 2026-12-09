"""Central configuration. Model names are config values so A/B runs can swap them."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

DATA_DIR = ROOT / "data" / "synthetic"
REPORTS_PATH = DATA_DIR / "reports.jsonl"
SEED_INCIDENTS_PATH = DATA_DIR / "seed_incidents.jsonl"
POISONED_PATH = DATA_DIR / "poisoned.jsonl"

STORAGE_DIR = ROOT / "storage"
CHROMA_DIR = STORAGE_DIR / "chroma"
PARENTS_PATH = STORAGE_DIR / "parents.json"
EXTRACTED_PATH = STORAGE_DIR / "extracted_incidents.jsonl"
COLLECTION = "drilllens_children"
LLM_CACHE_DIR = STORAGE_DIR / "llm_cache"

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
ANSWER_MODEL = os.getenv("DRILLLENS_ANSWER_MODEL", "anthropic/claude-sonnet-5.5")
# Output cap for the ANSWER call only (the judge and extractor send none). Not part of the cache key.
ANSWER_MAX_TOKENS = 4096
EXTRACT_MODEL = os.getenv("DRILLLENS_EXTRACT_MODEL", "anthropic/claude-haiku-5.5")  # extraction + filter parsing
JUDGE_MODEL = os.getenv("DRILLLENS_JUDGE_MODEL", "anthropic/claude-haiku-5.5")      # faithfulness judge
LABELER_MODEL = os.getenv("DRILLLENS_LABELER_MODEL", "anthropic/claude-opus-5.5")    # model-labels answers for judge checks
EMBED_MODEL = os.getenv("DRILLLENS_EMBED_MODEL", "BAAI/bge-small-en-v1.5")
RERANK_MODEL = os.getenv("DRILLLENS_RERANK_MODEL", "BAAI/bge-reranker-base")

TOP_K = 5


def max_usd_per_run() -> float:
    """Spend cap for one eval or extraction run (DRILLLENS_MAX_USD_PER_RUN, default 1.00)."""
    raw = os.getenv("DRILLLENS_MAX_USD_PER_RUN", "1.00")
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"DRILLLENS_MAX_USD_PER_RUN must be a number of US dollars, got {raw!r}") from None
    if value <= 0:
        raise ValueError(f"DRILLLENS_MAX_USD_PER_RUN must be positive, got {raw!r}")
    return value


def check_distinct_models() -> None:
    """The labeler must be a different model from the answer model and the judge model."""
    clash = [name for name, m in (("answer", ANSWER_MODEL), ("judge", JUDGE_MODEL)) if m == LABELER_MODEL]
    if clash:
        raise ValueError(f"DRILLLENS_LABELER_MODEL ({LABELER_MODEL}) must differ from the {' and '.join(clash)} model")
