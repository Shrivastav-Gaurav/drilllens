"""Thin OpenRouter client: structured output into a Pydantic model, plus cost and latency.

Every call goes through `structured()`, which:
  - serves repeat calls from an on-disk cache keyed by model + prompt + inputs + schema,
  - refuses to reach the network inside `no_llm_calls()`,
  - sends the OpenRouter attribution headers.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, TypeVar

from pydantic import BaseModel, ValidationError

from src.config import LLM_CACHE_DIR, OPENROUTER_BASE_URL

T = TypeVar("T", bound=BaseModel)
log = logging.getLogger("drilllens.llm")

OPENROUTER_HEADERS = {
    "HTTP-Referer": "https://github.com/Shrivastav-Gaurav/drilllens",
    "X-Title": "DrillLens",
}
CACHE_VERSION = 1  # bump to invalidate every cached reply


@dataclass
class Usage:
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0       # money actually spent on this call (0 for a cache hit)
    latency_s: float = 0.0
    cached: bool = False
    saved_usd: float = 0.0      # what a cache hit would have cost

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            model=self.model,
            prompt_tokens=self.prompt_tokens + other.prompt_tokens,
            completion_tokens=self.completion_tokens + other.completion_tokens,
            cost_usd=self.cost_usd + other.cost_usd,
            latency_s=self.latency_s + other.latency_s,
            cached=self.cached and other.cached,
            saved_usd=self.saved_usd + other.saved_usd,
        )


# --- cache ---------------------------------------------------------------------------------

class LLMCache:
    """One JSON file per call, named by the SHA-256 of everything that shapes the reply."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key(model: str, system: str, user: str, schema: dict) -> str:
        blob = json.dumps({"v": CACHE_VERSION, "model": model, "temperature": 0,
                           "system": system, "user": user, "schema": schema}, sort_keys=True)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def get(self, key: str) -> dict | None:
        path = self.root / f"{key}.json"
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def put(self, key: str, record: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.root / f"{key}.tmp"
        tmp.write_text(json.dumps(record, indent=1), encoding="utf-8")
        tmp.replace(self.root / f"{key}.json")

    def stats(self) -> dict:
        return {"hits": self.hits, "misses": self.misses}


_DEFAULT = object()
_cache: LLMCache | None = LLMCache(LLM_CACHE_DIR)


def configure_cache(enabled: bool, root: Path | None = None) -> LLMCache | None:
    """Turn the process-wide cache on or off (the --no-cache flag)."""
    global _cache
    _cache = LLMCache(root or LLM_CACHE_DIR) if enabled else None
    return _cache


def active_cache() -> LLMCache | None:
    return _cache


# --- call blocking ------------------------------------------------------------------------

class LLMCallsBlocked(RuntimeError):
    pass


_blocked = 0


@contextlib.contextmanager
def no_llm_calls():
    """Inside this block any call that would reach a model raises LLMCallsBlocked."""
    global _blocked
    _blocked += 1
    try:
        yield
    finally:
        _blocked -= 1


# --- transport -----------------------------------------------------------------------------

_client = None


def client():
    global _client
    if _client is None:
        from openai import OpenAI
        key = os.getenv("OPENROUTER_API_KEY")
        if not key:
            raise RuntimeError("OPENROUTER_API_KEY is not set (see .env.example)")
        _client = OpenAI(base_url=OPENROUTER_BASE_URL, api_key=key, default_headers=OPENROUTER_HEADERS)
    return _client


def strict_schema(schema: type[BaseModel]) -> dict:
    """Pydantic JSON schema with additionalProperties=false on every object (strict mode)."""
    def fix(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                node["additionalProperties"] = False
                node["required"] = list(node.get("properties", {}))
            for v in node.values():
                fix(v)
        elif isinstance(node, list):
            for v in node:
                fix(v)
        return node
    return fix(schema.model_json_schema())


Transport = Callable[[str, str, str, dict], tuple[str, Usage]]


class AnswerHitCap(RuntimeError):
    """The model stopped because it reached the output cap (finish reason "length")."""


def openrouter_transport(model: str, system: str, user: str, schema: dict,
                         max_tokens: int | None = None) -> tuple[str, Usage]:
    t0 = time.perf_counter()
    cap = {"max_tokens": max_tokens} if max_tokens else {}
    resp = client().chat.completions.create(
        model=model,
        temperature=0,
        **cap,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        response_format={"type": "json_schema",
                         "json_schema": {"name": schema.get("title", "Output"), "strict": True, "schema": schema}},
        extra_body={"usage": {"include": True}},
    )
    u = resp.usage
    extra = getattr(u, "model_extra", None) or {}
    usage = Usage(model=model, prompt_tokens=getattr(u, "prompt_tokens", 0) or 0,
                  completion_tokens=getattr(u, "completion_tokens", 0) or 0,
                  cost_usd=float(extra.get("cost") or 0.0), latency_s=time.perf_counter() - t0)
    if max_tokens and resp.choices[0].finish_reason == "length":
        raise AnswerHitCap(f"{model} reached the {max_tokens}-token output cap (finish reason: length)")
    return resp.choices[0].message.content or "", usage


# --- entry point ---------------------------------------------------------------------------

def structured(model: str, system: str, user: str, schema: type[T], *,
               cache=_DEFAULT, transport: Transport | None = None,
               max_tokens: int | None = None) -> tuple[T, Usage]:
    """Call `model` and parse the reply into `schema`. Raises pydantic.ValidationError on bad output.

    Only replies that parse are cached, so a bad reply is retried for real next time.
    """
    cache = _cache if cache is _DEFAULT else cache
    js = strict_schema(schema)
    key = LLMCache.key(model, system, user, js) if cache is not None else None

    if cache is not None:
        t0 = time.perf_counter()
        rec = cache.get(key)
        if rec is not None:
            try:
                parsed = schema.model_validate_json(rec["content"])
            except (ValidationError, KeyError, TypeError):
                parsed = None
            if parsed is not None:
                cache.hits += 1
                saved = float(rec.get("usage", {}).get("cost_usd", 0.0))
                log.info("cache hit %s %s (saved $%.4f)", model, key[:12], saved)
                return parsed, Usage(model=model, cached=True, saved_usd=saved,
                                     latency_s=time.perf_counter() - t0)
        cache.misses += 1

    if _blocked:
        raise LLMCallsBlocked(f"LLM call to {model} attempted while calls are blocked")

    extra = {"max_tokens": max_tokens} if max_tokens else {}  # never part of the cache key
    content, usage = (transport or openrouter_transport)(model, system, user, js, **extra)
    parsed = schema.model_validate_json(content)
    if cache is not None:
        cache.put(key, {"model": model, "content": content,
                        "usage": {"prompt_tokens": usage.prompt_tokens,
                                  "completion_tokens": usage.completion_tokens,
                                  "cost_usd": usage.cost_usd}})
    return parsed, usage
