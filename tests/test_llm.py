from __future__ import annotations

import json

import httpx
import pytest

from trendengine.core.models import JudgeResult
from trendengine.llm.providers import Gemini, Groq
from trendengine.llm.router import LLMRouter, LLMUnavailable, extract_json

from .conftest import jresp, mock_http


class Scripted:
    def __init__(self, name, replies):
        self.name, self.replies, self.prompts = name, list(replies), []

    def complete(self, system, prompt, temperature):
        self.prompts.append(prompt)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


GOOD = json.dumps({"verdicts": [{"index": 0, "score": 7, "note": "ok"}]})


def router(settings, store, providers):
    return LLMRouter(settings, store, providers, sleep=lambda s: None)


def test_extract_json_handles_fences_and_prose():
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Sure! {"a": [1, 2]} hope that helps') == {"a": [1, 2]}


def test_retries_invalid_json_with_error_feedback(settings, store):
    p = Scripted("p", ["not json at all", GOOD])
    out = router(settings, store, [p]).json("judge", "sys", "prompt", JudgeResult)
    assert out.verdicts[0].score == 7
    assert "previous answer was invalid" in p.prompts[1]


def test_falls_back_to_next_provider_and_caches(settings, store):
    a = Scripted("a", [RuntimeError("429 quota")])
    b = Scripted("b", [GOOD])
    r = router(settings, store, [a, b])
    assert r.json("judge", "sys", "prompt", JudgeResult).verdicts[0].index == 0
    # second identical call is served from cache: no provider is touched
    r2 = router(settings, store, [Scripted("c", [])])
    assert r2.json("judge", "sys", "prompt", JudgeResult).verdicts[0].score == 7


def test_daily_budget_is_enforced(settings, store):
    settings.llm.max_calls_per_day = 1
    r = router(settings, store, [Scripted("p", [GOOD, GOOD])])
    r.json("judge", "sys", "one", JudgeResult)
    with pytest.raises(LLMUnavailable, match="budget"):
        r.json("judge", "sys", "two", JudgeResult)


def test_gemini_and_groq_request_shapes(settings, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    monkeypatch.setenv("GROQ_API_KEY", "q")
    seen = {}

    def handler(req: httpx.Request):
        body = json.loads(req.content)
        if "generativelanguage" in str(req.url):
            seen["gemini"] = (req.headers["x-goog-api-key"], body["generationConfig"]["responseMimeType"])
            return jresp({"candidates": [{"content": {"parts": [{"text": GOOD}]}}]})
        seen["groq"] = (req.headers["authorization"], body["response_format"]["type"])
        return jresp({"choices": [{"message": {"content": GOOD}}]})

    http = mock_http(handler)
    assert Gemini(http, settings).complete("s", "p", 0.5) == GOOD
    assert Groq(http, settings).complete("s", "p", 0.5) == GOOD
    assert seen == {"gemini": ("g", "application/json"), "groq": ("Bearer q", "json_object")}
    assert "key=" not in str(seen)  # API key goes in a header, never the URL
