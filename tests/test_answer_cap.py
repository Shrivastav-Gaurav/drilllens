"""The answer call carries an output cap; the judge does not; the cache key ignores it; keys are redacted."""
import types

import pytest
from pydantic import BaseModel

from src.config import ANSWER_MAX_TOKENS
from src.eval.run_eval import redact_keys, run_questions, run_metadata
from src.llm import AnswerHitCap, LLMCache, Usage, openrouter_transport, structured


class Out(BaseModel):
    a: int


def test_key_shaped_string_is_redacted():
    body = "{'message': 'bad key sk-or-v1-abcdef1234567890abcdef', 'x': 'sk-ant-api03-ZZZZZZZZZZ'}"
    out = redact_keys(body)
    assert "abcdef1234567890" not in out and "ZZZZZZZZZZ" not in out
    assert out.count("sk-REDACTED") == 2


def test_plain_text_survives_redaction():
    assert redact_keys("error 402: add credits") == "error 402: add credits"


def test_cap_is_4096_and_not_in_cache_key():
    assert ANSWER_MAX_TOKENS == 4096
    assert LLMCache.key("m", "s", "u", {"t": 1}) == LLMCache.key("m", "s", "u", {"t": 1})
    import inspect
    assert "max_tokens" not in inspect.signature(LLMCache.key).parameters


def test_structured_passes_cap_only_when_given():
    seen = []

    def transport(model, system, user, schema, **kw):
        seen.append(kw)
        return '{"a": 1}', Usage(model=model)

    structured("m", "s", "u", Out, cache=None, transport=transport)
    structured("m", "s", "u", Out, cache=None, transport=transport, max_tokens=4096)
    assert seen == [{}, {"max_tokens": 4096}]


def test_answer_call_sends_cap_and_judge_does_not(monkeypatch):
    import src.query.engine as engine
    import src.eval.judge as judge
    calls = []
    monkeypatch.setattr(engine, "structured", lambda *a, **kw: calls.append(("answer", kw)) or (None, None))
    engine.answer_llm("s", "u")
    assert calls == [("answer", {"max_tokens": 4096})]
    import inspect
    assert "max_tokens" not in inspect.getsource(judge)


def _fake_client(finish):
    msg = types.SimpleNamespace(content='{"a": 1}')
    choice = types.SimpleNamespace(message=msg, finish_reason=finish)
    usage = types.SimpleNamespace(prompt_tokens=1, completion_tokens=1, model_extra={"cost": 0.0})
    sent = {}

    def create(**kw):
        sent.update(kw)
        return types.SimpleNamespace(choices=[choice], usage=usage)
    client = types.SimpleNamespace(chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=create)))
    return client, sent


def test_request_carries_max_tokens_and_length_finish_raises(monkeypatch):
    import src.llm as llm
    client, sent = _fake_client("stop")
    monkeypatch.setattr(llm, "client", lambda: client)
    openrouter_transport("m", "s", "u", {"title": "Out"}, max_tokens=4096)
    assert sent["max_tokens"] == 4096
    client, sent = _fake_client("stop")
    monkeypatch.setattr(llm, "client", lambda: client)
    openrouter_transport("m", "s", "u", {"title": "Out"})
    assert "max_tokens" not in sent
    client, _ = _fake_client("length")
    monkeypatch.setattr(llm, "client", lambda: client)
    with pytest.raises(AnswerHitCap):
        openrouter_transport("m", "s", "u", {"title": "Out"}, max_tokens=4096)


def test_run_stops_cleanly_when_an_answer_hits_the_cap():
    from src.eval.run_eval import Budget
    golden = [{"id": "q1"}, {"id": "q2"}]

    def ask(q):
        if q["id"] == "q2":
            raise AnswerHitCap("reached the cap")
        return types.SimpleNamespace(cost_usd=0.01)
    results, stopped = run_questions(golden, ask, Budget(max_usd=1.0))
    assert len(results) == 1 and "output cap" in stopped and "q2" in stopped and "1/2" in stopped


def test_run_file_records_the_cap():
    cfg = types.SimpleNamespace()
    import dataclasses

    @dataclasses.dataclass
    class C:
        rerank: bool = False
    meta = run_metadata(C(), "full", "tune", None, None, None)
    assert meta["config"]["answer_max_tokens"] == 4096
