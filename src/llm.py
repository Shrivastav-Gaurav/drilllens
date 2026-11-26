"""Thin OpenRouter client: structured output into a Pydantic model, plus cost and latency."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import TypeVar

from openai import OpenAI
from pydantic import BaseModel

from src.config import OPENROUTER_BASE_URL

T = TypeVar("T", bound=BaseModel)


@dataclass
class Usage:
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    latency_s: float = 0.0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            model=self.model,
            prompt_tokens=self.prompt_tokens + other.prompt_tokens,
            completion_tokens=self.completion_tokens + other.completion_tokens,
            cost_usd=self.cost_usd + other.cost_usd,
            latency_s=self.latency_s + other.latency_s,
        )


_client: OpenAI | None = None


def client() -> OpenAI:
    global _client
    if _client is None:
        key = os.getenv("OPENROUTER_API_KEY")
        if not key:
            raise RuntimeError("OPENROUTER_API_KEY is not set (see .env.example)")
        _client = OpenAI(base_url=OPENROUTER_BASE_URL, api_key=key)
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


def structured(model: str, system: str, user: str, schema: type[T]) -> tuple[T, Usage]:
    """Call `model` and parse the reply into `schema`. Raises pydantic.ValidationError on bad output."""
    t0 = time.perf_counter()
    resp = client().chat.completions.create(
        model=model,
        temperature=0,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        response_format={
            "type": "json_schema",
            "json_schema": {"name": schema.__name__, "strict": True, "schema": strict_schema(schema)},
        },
        extra_body={"usage": {"include": True}},
    )
    latency = time.perf_counter() - t0
    u = resp.usage
    extra = getattr(u, "model_extra", None) or {}
    usage = Usage(
        model=model,
        prompt_tokens=getattr(u, "prompt_tokens", 0) or 0,
        completion_tokens=getattr(u, "completion_tokens", 0) or 0,
        cost_usd=float(extra.get("cost") or 0.0),
        latency_s=latency,
    )
    content = resp.choices[0].message.content or ""
    return schema.model_validate_json(content), usage
