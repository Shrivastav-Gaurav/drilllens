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
SMALL_MODEL = os.getenv("DRILLLENS_SMALL_MODEL", "anthropic/claude-haiku-5.5")
ANSWER_MODEL = os.getenv("DRILLLENS_ANSWER_MODEL", "anthropic/claude-sonnet-5.5")
EMBED_MODEL = os.getenv("DRILLLENS_EMBED_MODEL", "BAAI/bge-small-en-v1.5")
RERANK_MODEL = os.getenv("DRILLLENS_RERANK_MODEL", "BAAI/bge-reranker-base")

TOP_K = 5
