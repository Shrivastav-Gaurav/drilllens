import json

import pytest
from pydantic import BaseModel, ValidationError

from src import llm
from src.llm import LLMCache, LLMCallsBlocked, Usage, no_llm_calls, structured


class Out(BaseModel):
    answer: str


class Other(BaseModel):
    answer: str
    extra: int


class FakeTransport:
    def __init__(self, content='{"answer": "ok"}', cost=0.01):
        self.content, self.cost, self.calls = content, cost, []

    def __call__(self, model, system, user, schema):
        self.calls.append((model, system, user))
        return self.content, Usage(model=model, prompt_tokens=10, completion_tokens=2, cost_usd=self.cost)


@pytest.fixture
def cache(tmp_path):
    return LLMCache(tmp_path / "cache")


def call(cache, transport, model="m", system="s", user="u", schema=Out):
    return structured(model, system, user, schema, cache=cache, transport=transport)


def test_miss_calls_the_model_and_stores_the_reply(cache):
    t = FakeTransport()
    out, usage = call(cache, t)
    assert out.answer == "ok" and len(t.calls) == 1
    assert usage.cost_usd == 0.01 and not usage.cached
    assert (cache.hits, cache.misses) == (0, 1)


def test_identical_call_is_served_from_disk_for_free(cache):
    t = FakeTransport()
    call(cache, t)
    out, usage = call(cache, t)
    assert out.answer == "ok"
    assert len(t.calls) == 1                  # no second model call
    assert usage.cached and usage.cost_usd == 0.0
    assert usage.saved_usd == 0.01            # what the original call cost
    assert cache.hits == 1


def test_cache_survives_a_new_cache_object(tmp_path):
    t = FakeTransport()
    call(LLMCache(tmp_path / "c"), t)
    fresh = LLMCache(tmp_path / "c")
    call(fresh, t)
    assert len(t.calls) == 1 and fresh.hits == 1


@pytest.mark.parametrize("change", [dict(model="m2"), dict(system="s2"), dict(user="u2"), dict(schema=Other)])
def test_key_covers_model_prompt_inputs_and_schema(cache, change):
    t = FakeTransport(content='{"answer": "ok", "extra": 1}')
    call(cache, t)
    call(cache, t, **change)
    assert len(t.calls) == 2


def test_no_cache_always_calls_the_model(tmp_path):
    t = FakeTransport()
    call(None, t)
    call(None, t)
    assert len(t.calls) == 2


def test_invalid_model_output_is_not_cached(cache):
    bad = FakeTransport(content='{"wrong": 1}')
    with pytest.raises(ValidationError):
        call(cache, bad)
    good = FakeTransport()
    call(cache, good)
    assert len(good.calls) == 1               # the bad reply did not poison the cache


def test_corrupt_cache_entry_is_treated_as_a_miss(cache):
    t = FakeTransport()
    call(cache, t)
    for f in cache.root.glob("*.json"):
        f.write_text("not json", encoding="utf-8")
    call(cache, t)
    assert len(t.calls) == 2


def test_cache_hit_is_logged(cache, caplog):
    t = FakeTransport()
    call(cache, t)
    with caplog.at_level("INFO", logger="drilllens.llm"):
        call(cache, t)
    assert any("cache hit" in r.message for r in caplog.records)


def test_cache_files_are_readable_json(cache):
    call(cache, FakeTransport())
    rec = json.loads(next(cache.root.glob("*.json")).read_text(encoding="utf-8"))
    assert rec["model"] == "m" and rec["content"] == '{"answer": "ok"}'


def test_blocked_calls_raise_before_reaching_the_model(cache):
    t = FakeTransport()
    with no_llm_calls():
        with pytest.raises(LLMCallsBlocked):
            call(cache, t)
    assert t.calls == []


def test_blocked_calls_still_allow_cache_hits(cache):
    t = FakeTransport()
    call(cache, t)
    with no_llm_calls():
        out, _ = call(cache, t)
    assert out.answer == "ok"


def test_openrouter_headers_identify_the_project():
    assert llm.OPENROUTER_HEADERS == {
        "HTTP-Referer": "https://github.com/Shrivastav-Gaurav/drilllens",
        "X-Title": "DrillLens",
    }


def test_client_sends_openrouter_headers(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key-not-real")
    monkeypatch.setattr(llm, "_client", None)
    c = llm.client()
    assert c.default_headers["HTTP-Referer"] == "https://github.com/Shrivastav-Gaurav/drilllens"
    assert c.default_headers["X-Title"] == "DrillLens"
    monkeypatch.setattr(llm, "_client", None)
