from __future__ import annotations

import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import httpx
import pytest

from trendengine.feedback.reweight import engagement, suggest_weights
from trendengine.llm.fake import fake_llm
from trendengine.llm.router import LLMRouter
from trendengine.pipeline.generate import generate_draft
from trendengine.publish.instagram import Instagram, PublishError
from trendengine.sinks.notion import Notion

from .conftest import jresp, mock_http
from .test_pipeline import _idea


@pytest.fixture
def notion_env(monkeypatch):
    monkeypatch.setenv("NOTION_TOKEN", "n")
    monkeypatch.setenv("NOTION_DATABASE_ID", "db1")
    monkeypatch.setenv("IG_ACCESS_TOKEN", "t")
    monkeypatch.setenv("IG_USER_ID", "42")


def test_next_slot_skips_past_and_taken(settings):
    n = Notion(mock_http(lambda r: jresp({})), settings)
    tz = ZoneInfo("Asia/Kolkata")
    now = datetime(2026, 12, 9, 14, 0, tzinfo=tz).astimezone(timezone.utc)  # after the 13:00 slot
    first = n.next_slot(now, set())
    assert first.astimezone(tz).hour == 19
    second = n.next_slot(now, {first.strftime("%Y-%m-%dT%H")})
    assert second.astimezone(tz).hour == 21


def test_upsert_creates_page_with_body(settings, store, notion_env):
    idea = _idea()
    draft = generate_draft(idea, LLMRouter(settings, store, [], fake=fake_llm), settings)
    created = {}

    def handler(req: httpx.Request):
        if req.url.path.endswith("/query"):
            return jresp({"results": [], "has_more": False})
        if req.url.path == "/v1/pages":
            created.update(json.loads(req.content))
            return jresp({"id": "page1"})
        raise AssertionError(req.url)

    page_id = Notion(mock_http(handler), settings).upsert_idea(idea, draft, "2026-12-09")
    assert page_id == "page1"
    props = created["properties"]
    assert props["Status"]["select"]["name"] == "New"
    assert props["Hook"]["rich_text"][0]["text"]["content"] == draft.best_hook.text
    types = [b["type"] for b in created["children"]]
    assert "table" in types and "to_do" in types and len(types) <= 100


def test_upsert_existing_only_refreshes_score(settings, notion_env):
    patched = {}

    def handler(req: httpx.Request):
        if req.url.path.endswith("/query"):
            return jresp({"results": [{"id": "old"}], "has_more": False})
        if req.method == "PATCH":
            patched.update(json.loads(req.content)["properties"])
            return jresp({})
        raise AssertionError("must not create a duplicate")

    Notion(mock_http(handler), settings).upsert_idea(_idea(), None, "2026-12-09")
    assert "Score" in patched and "Hook" not in patched and "Status" not in patched


def test_reel_publish_flow(settings, notion_env):
    settings.publishing.container_poll_seconds = 0
    statuses = iter(["IN_PROGRESS", "FINISHED"])
    calls = []

    def handler(req: httpx.Request):
        calls.append((req.method, req.url.path))
        assert req.headers["authorization"] == "Bearer t"
        if req.url.path.endswith("/42/media"):
            body = dict(x.split("=") for x in req.content.decode().split("&"))
            assert body["media_type"] == "REELS"
            return jresp({"id": "c1"})
        if req.url.path.endswith("/c1"):
            return jresp({"status_code": next(statuses)})
        if req.url.path.endswith("/media_publish"):
            return jresp({"id": "m1"})
        if req.url.path.endswith("/m1"):
            return jresp({"permalink": "https://instagram.com/reel/abc"})
        raise AssertionError(req.url)

    ig = Instagram(mock_http(handler), settings, sleep=lambda s: None)
    assert ig.publish("Reel", ["https://files/v.mp4"], "cap") == ("m1", "https://instagram.com/reel/abc")


def test_publish_errors_are_readable(settings, notion_env):
    ig = Instagram(mock_http(lambda r: jresp({"id": "c1"} if r.method == "POST" else
                                             {"status_code": "ERROR", "status": "bad codec"})),
                   settings, sleep=lambda s: None)
    with pytest.raises(PublishError, match="bad codec"):
        ig.publish("Reel", ["https://files/v.mp4"], "cap")
    with pytest.raises(PublishError, match="Final media"):
        ig.publish("Reel", [], "cap")


def test_feedback_shifts_weight_toward_predictive_factor():
    rows = []
    for i in range(12):
        nf = i / 11
        rows.append(({"reach": 1000, "saves": 100 * nf, "shares": 50 * nf},
                     {"velocity": 0.5, "emotion": (i % 3) / 2, "niche_fit": nf, "format_fit": 0.5}))
    current = {"velocity": 0.35, "emotion": 0.2, "niche_fit": 0.3, "format_fit": 0.15}
    corr, new = suggest_weights(rows, current, 0.5)
    assert corr["niche_fit"] > 0.9
    assert new["niche_fit"] > current["niche_fit"]
    assert abs(sum(new.values()) - 1) < 0.01
    assert engagement({"reach": 100, "shares": 1}) == 0.04
