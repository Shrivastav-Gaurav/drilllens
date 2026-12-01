"""Cost estimates for paid eval steps, computed before any model is called.

Prices come from OpenRouter's free /models endpoint (no key needed). Token counts are
approximated as characters / 4 and output length is an assumed figure, so an estimate is a
rough guide, not a quote. Calls already in the LLM cache are counted as $0.
"""

from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass

from src.config import OPENROUTER_BASE_URL
from src.llm import LLMCache, active_cache, strict_schema

CHARS_PER_TOKEN = 4
SAFETY_FACTOR = 1.5   # the upper figure shown next to the estimate


def fetch_prices(models: list[str], url: str = OPENROUTER_BASE_URL + "/models") -> dict[str, tuple[float, float]]:
    """{model: (usd per prompt token, usd per completion token)} from the public model list."""
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "drilllens"}), timeout=30) as r:
        data = json.load(r)["data"]
    prices = {m["id"]: (float(m["pricing"]["prompt"]), float(m["pricing"]["completion"])) for m in data}
    missing = [m for m in models if m not in prices]
    if missing:
        raise KeyError(f"not in OpenRouter's model list: {missing}")
    return {m: prices[m] for m in models}


@dataclass
class Call:
    label: str
    model: str
    system: str
    user: str
    schema: type
    out_tokens: int


def estimate_call(c: Call, price: tuple[float, float], cache: LLMCache | None) -> tuple[float, bool]:
    """(estimated USD, was_cached)."""
    if cache is not None and cache.get(LLMCache.key(c.model, c.system, c.user, strict_schema(c.schema))):
        return 0.0, True
    in_tokens = (len(c.system) + len(c.user)) / CHARS_PER_TOKEN
    return in_tokens * price[0] + c.out_tokens * price[1], False


def estimate(calls: list[Call], prices: dict[str, tuple[float, float]], cache: LLMCache | None = None) -> dict:
    """Per-label totals: {label: {"model", "calls", "cached", "usd"}} and a grand total."""
    cache = active_cache() if cache is None else cache
    rows: dict[str, dict] = {}
    for c in calls:
        usd, cached = estimate_call(c, prices[c.model], cache)
        r = rows.setdefault(c.label, {"model": c.model, "calls": 0, "cached": 0, "usd": 0.0})
        r["calls"] += 1
        r["cached"] += cached
        r["usd"] += usd
    return {"rows": rows, "total_usd": sum(r["usd"] for r in rows.values())}


def print_estimate(est: dict) -> None:
    print(f"{'step':34} {'model':30} {'calls':>5} {'cached':>6} {'est USD':>9}")
    for label, r in est["rows"].items():
        print(f"{label:34} {r['model']:30} {r['calls']:>5} {r['cached']:>6} {r['usd']:>9.4f}")
    t = est["total_usd"]
    print(f"{'TOTAL':34} {'':30} {'':>5} {'':>6} {t:>9.4f}   (upper figure x{SAFETY_FACTOR}: ${t * SAFETY_FACTOR:.4f})")
    print("tokens approximated as characters / 4; output lengths are assumed; cache hits count as $0")
