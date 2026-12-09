from __future__ import annotations

import httpx

from trendengine.core.models import RunReport, SourceName
from trendengine.sources.apify import Apify, num
from trendengine.sources.base import FallbackChain
from trendengine.sources.collect import collect, load_fixture_signals
from trendengine.sources.reddit import RedditOAuth, reddit_public
from trendengine.sources.trends import parse_rss, slope
from trendengine.sources.youtube import YouTubeAPI

from .conftest import jresp, mock_http

RSS = """<?xml version="1.0"?>
<rss xmlns:ht="https://trends.google.com/trending/rss" version="2.0"><channel>
<item><title>ai agents jobs</title><ht:approx_traffic>50,000+</ht:approx_traffic>
<pubDate>Wed, 09 Dec 2026 06:00:00 -0800</pubDate>
<ht:news_item><ht:news_item_title>Firms trial AI agents</ht:news_item_title>
<ht:news_item_url>https://news.example.com/a</ht:news_item_url></ht:news_item></item>
<item><title>big match</title><ht:approx_traffic>2M+</ht:approx_traffic></item>
</channel></rss>"""

LISTING = {"data": {"children": [
    {"data": {"id": "p1", "title": "AI took my job", "permalink": "/r/jobs/comments/p1/x/", "subreddit": "jobs",
              "created_utc": 1765000000, "score": 120, "num_comments": 40, "upvote_ratio": 0.9}},
    {"data": {"id": "p2", "title": "pinned rules", "stickied": True}},
]}}


def test_num_parses_traffic_suffixes():
    assert num("50,000+") == 50000
    assert num("2M+") == 2_000_000
    assert num(None) == 0


def test_parse_rss():
    sigs = parse_rss(RSS, "US")
    assert [s.title for s in sigs] == ["ai agents jobs", "big match"]
    assert sigs[0].metrics["traffic"] == 50000
    assert sigs[0].url == "https://news.example.com/a"
    assert sigs[0].published_at is not None


def test_reddit_public_skips_stickied(settings):
    settings.sources.reddit.subreddits = ["jobs"]
    settings.sources.reddit.listings = ["rising"]
    http = mock_http(lambda req: jresp(LISTING))
    sigs = reddit_public(http, settings)
    assert len(sigs) == 1 and sigs[0].source is SourceName.reddit
    assert sigs[0].url == "https://www.reddit.com/r/jobs/comments/p1/x/"


def test_reddit_oauth_flow(settings, monkeypatch):
    monkeypatch.setenv("REDDIT_CLIENT_ID", "id")
    monkeypatch.setenv("REDDIT_CLIENT_SECRET", "secret")
    settings.sources.reddit.subreddits = ["jobs"]
    settings.sources.reddit.listings = ["hot"]

    def handler(req: httpx.Request):
        if req.url.path == "/api/v1/access_token":
            return jresp({"access_token": "tok"})
        assert req.headers["authorization"] == "bearer tok"
        return jresp(LISTING)

    assert len(RedditOAuth(mock_http(handler), settings).fetch()) == 1


def test_youtube_api_hydrates_stats(settings, monkeypatch):
    monkeypatch.setenv("YOUTUBE_API_KEY", "k")
    settings.sources.youtube.categories = []
    settings.sources.youtube.seed_queries = ["ai jobs"]

    def handler(req: httpx.Request):
        p = req.url.path
        if p.endswith("/search"):
            return jresp({"items": [{"id": {"videoId": "v1"}}]})
        if p.endswith("/videos"):
            return jresp({"items": [{"id": "v1", "snippet": {"title": "AI jobs", "channelId": "c1",
                                                             "channelTitle": "Ch", "publishedAt": "2026-12-08T00:00:00Z"},
                                     "statistics": {"viewCount": "1000", "likeCount": "10", "commentCount": "5"}}]})
        if p.endswith("/channels"):
            return jresp({"items": [{"id": "c1", "statistics": {"subscriberCount": "500"}}]})
        raise AssertionError(p)

    sigs = YouTubeAPI(mock_http(handler), settings).fetch()
    assert sigs[0].metrics == {"views": 1000, "likes": 10, "comments": 5, "subscribers": 500}


def test_fallback_chain_records_errors_and_uses_next():
    sample = load_fixture_signals()[:2]

    def broken():
        raise RuntimeError("primary down")

    res = FallbackChain("reddit", [("a", broken), ("b", lambda: []), ("c", lambda: sample)]).run()
    assert res.provider == "c" and res.signals == sample
    assert set(res.errors) == {"a", "b"} and res.degraded


def test_collect_without_keys_degrades_but_continues(settings, monkeypatch):
    for k in ("YOUTUBE_API_KEY", "REDDIT_CLIENT_ID", "APIFY_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    settings.sources.trends.geos = ["US"]
    settings.sources.reddit.subreddits = ["jobs"]
    settings.sources.reddit.listings = ["rising"]

    def handler(req: httpx.Request):
        if "trends.google.com" in str(req.url):
            return httpx.Response(200, text=RSS)
        if req.url.host == "www.reddit.com":
            return jresp(LISTING)
        return httpx.Response(500)

    http = mock_http(handler)
    report = RunReport(run_date="2026-12-09")
    sigs = collect(settings, http, Apify(http), report)
    assert report.signals == {"youtube": 0, "reddit": 1, "trends": 2}
    assert report.providers_used["reddit"] == "reddit_public_json"
    assert "youtube" in report.degraded and "reddit" in report.degraded
    assert len(sigs) == 3


def test_slope_sign():
    assert slope([1, 2, 3, 4, 5]) > 0
    assert slope([5, 4, 3, 2, 1]) < 0
