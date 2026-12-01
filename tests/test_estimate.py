from src.eval.estimate import Call, estimate
from src.eval.judge import JudgeOutput
from src.llm import LLMCache, strict_schema

PRICES = {"m/x": (0.000001, 0.000010)}


def call(user="u" * 400, out=100):
    return Call("step", "m/x", "s" * 400, user, JudgeOutput, out)


def test_estimate_from_characters_and_assumed_output(tmp_path):
    est = estimate([call(), call()], PRICES, LLMCache(tmp_path))
    # (800 chars / 4) tokens * 1e-6 + 100 * 1e-5 = 0.0002 + 0.001, twice
    assert abs(est["total_usd"] - 0.0024) < 1e-9
    assert est["rows"]["step"]["calls"] == 2 and est["rows"]["step"]["cached"] == 0


def test_cached_calls_cost_nothing(tmp_path):
    cache = LLMCache(tmp_path)
    c = call()
    cache.put(LLMCache.key(c.model, c.system, c.user, strict_schema(JudgeOutput)), {"content": "{}"})
    est = estimate([c, call(user="different" * 50)], PRICES, cache)
    assert est["rows"]["step"]["cached"] == 1
    assert 0 < est["total_usd"] < 0.0024
