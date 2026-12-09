"""YouTube: Data API v3 (primary) -> Apify scraper (fallback)."""

from __future__ import annotations

from datetime import timedelta

from ..core.config import Settings, secret
from ..core.http import Http
from ..core.models import RawSignal, SourceName, utcnow
from ..core.timeutil import parse_dt
from .apify import Apify, num, pick
from .base import FallbackChain, SkipProvider

API = "https://www.googleapis.com/youtube/v3"


class YouTubeAPI:
    def __init__(self, http: Http, settings: Settings):
        self.http = http
        self.cfg = settings.sources.youtube

    @property
    def key(self) -> str:
        k = secret("YOUTUBE_API_KEY")
        if not k:
            raise SkipProvider("YOUTUBE_API_KEY not set")
        return k

    def _get(self, path: str, **params) -> dict:
        return self.http.get_json(f"{API}/{path}", params={**params, "key": self.key})

    def fetch(self) -> list[RawSignal]:
        ids: list[str] = []
        # 1 unit each: what's popular in Science & Tech / Education right now
        for cat in self.cfg.categories:
            try:
                data = self._get("videos", part="id", chart="mostPopular", regionCode=self.cfg.region,
                                 videoCategoryId=cat, maxResults=50)
                ids += [it["id"] for it in data.get("items", [])]
            except Exception:
                continue  # some categories have no chart in some regions
        # 100 units each: fresh videos on our seed topics, most-viewed first
        after = (utcnow() - timedelta(hours=self.cfg.lookback_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for q in self.cfg.seed_queries[: self.cfg.max_search_queries]:
            data = self._get("search", part="id", q=q, type="video", order="viewCount",
                             publishedAfter=after, maxResults=15, relevanceLanguage="en")
            ids += [it["id"]["videoId"] for it in data.get("items", []) if it.get("id", {}).get("videoId")]
        ids = list(dict.fromkeys(ids))
        return self._hydrate(ids)

    def _hydrate(self, ids: list[str]) -> list[RawSignal]:
        videos: list[dict] = []
        for i in range(0, len(ids), 50):
            data = self._get("videos", part="snippet,statistics", id=",".join(ids[i:i + 50]))
            videos += data.get("items", [])
        channel_ids = list({v["snippet"]["channelId"] for v in videos})
        subs: dict[str, float] = {}
        for i in range(0, len(channel_ids), 50):
            data = self._get("channels", part="statistics", id=",".join(channel_ids[i:i + 50]))
            for c in data.get("items", []):
                subs[c["id"]] = float(c.get("statistics", {}).get("subscriberCount", 0) or 0)
        out = []
        for v in videos:
            sn, st = v["snippet"], v.get("statistics", {})
            out.append(RawSignal(
                source=SourceName.youtube,
                id=v["id"],
                title=sn.get("title", ""),
                text=(sn.get("description") or "")[:500],
                url=f"https://www.youtube.com/watch?v={v['id']}",
                community=sn.get("channelTitle", ""),
                published_at=parse_dt(sn.get("publishedAt")),
                metrics={
                    "views": float(st.get("viewCount", 0) or 0),
                    "likes": float(st.get("likeCount", 0) or 0),
                    "comments": float(st.get("commentCount", 0) or 0),
                    "subscribers": subs.get(sn.get("channelId", ""), 0.0),
                },
            ))
        return out

    def ping(self) -> str:
        self._get("videos", part="id", chart="mostPopular", regionCode=self.cfg.region, maxResults=1)
        return "ok"


def apify_youtube(apify: Apify, settings: Settings) -> list[RawSignal]:
    cfg = settings.sources.youtube
    items = apify.run(settings.apify.youtube_actor, {
        "searchQueries": cfg.seed_queries[: cfg.max_search_queries],
        "maxResults": 10,
        "dateFilter": "today",
        "sortingOrder": "views",
    }, max_items=150)
    out = []
    for it in items:
        url = pick(it, "url", "videoUrl", default="")
        vid = pick(it, "id", "videoId", default=url)
        if not vid:
            continue
        out.append(RawSignal(
            source=SourceName.youtube, id=str(vid), title=pick(it, "title", default=""),
            text=str(pick(it, "text", "description", default=""))[:500], url=url,
            community=pick(it, "channelName", "channelTitle", default=""),
            published_at=parse_dt(pick(it, "date", "uploadDate", "publishedAt")),
            metrics={
                "views": num(pick(it, "viewCount", "views")),
                "likes": num(pick(it, "likes", "likeCount")),
                "comments": num(pick(it, "commentsCount", "commentCount")),
                "subscribers": num(pick(it, "numberOfSubscribers", "subscriberCount")),
            },
        ))
    return out


def youtube_chain(http: Http, apify: Apify, settings: Settings) -> FallbackChain:
    api = YouTubeAPI(http, settings)
    return FallbackChain("youtube", [
        ("youtube_api", api.fetch),
        ("apify", lambda: apify_youtube(apify, settings)),
    ])
