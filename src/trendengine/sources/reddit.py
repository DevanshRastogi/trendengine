"""Reddit: OAuth API (primary) -> public .json (fallback) -> Apify (last resort)."""

from __future__ import annotations

import re

from ..core.config import Settings, secret
from ..core.http import Http
from ..core.models import RawSignal, SourceName
from ..core.timeutil import parse_dt
from .apify import Apify, num, pick
from .base import FallbackChain, SkipProvider


def _user_agent() -> str:
    return secret("REDDIT_USER_AGENT") or "trendengine/0.1"


def _parse_listing(data: dict, subreddit: str) -> list[RawSignal]:
    out = []
    for child in data.get("data", {}).get("children", []):
        p = child.get("data", {})
        if p.get("stickied") or p.get("over_18"):
            continue
        out.append(RawSignal(
            source=SourceName.reddit,
            id=p.get("id", ""),
            title=p.get("title", ""),
            text=(p.get("selftext") or "")[:500],
            url="https://www.reddit.com" + p.get("permalink", ""),
            community=p.get("subreddit", subreddit),
            published_at=parse_dt(p.get("created_utc")),
            metrics={
                "score": float(p.get("score", 0) or 0),
                "comments": float(p.get("num_comments", 0) or 0),
                "upvote_ratio": float(p.get("upvote_ratio", 0) or 0),
            },
        ))
    return out


def _each_listing(cfg, fetch) -> list[RawSignal]:
    """Fetch every subreddit/listing; one blocked subreddit must not lose the rest. Raise only if all fail."""
    out: list[RawSignal] = []
    errors: list[str] = []
    for sub in cfg.subreddits:
        for listing in cfg.listings:
            try:
                out += _parse_listing(fetch(sub, listing), sub)
            except Exception as e:
                errors.append(f"r/{sub}/{listing}: {e}")
    if not out and errors:
        raise RuntimeError(f"all {len(errors)} listings failed, first: {errors[0]}")
    return _dedupe(out)


def _dedupe(signals: list[RawSignal]) -> list[RawSignal]:
    seen: dict[str, RawSignal] = {}
    for s in signals:
        seen.setdefault(s.id, s)
    return list(seen.values())


class RedditOAuth:
    def __init__(self, http: Http, settings: Settings):
        self.http = http
        self.cfg = settings.sources.reddit
        self._token: str | None = None

    def token(self) -> str:
        if self._token:
            return self._token
        cid, csec = secret("REDDIT_CLIENT_ID"), secret("REDDIT_CLIENT_SECRET")
        if not (cid and csec):
            raise SkipProvider("REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET not set")
        data = self.http.post_json(
            "https://www.reddit.com/api/v1/access_token",
            auth=(cid, csec), data={"grant_type": "client_credentials"},
            headers={"User-Agent": _user_agent()},
        )
        self._token = data["access_token"]
        return self._token

    def fetch(self) -> list[RawSignal]:
        headers = {"Authorization": f"bearer {self.token()}", "User-Agent": _user_agent()}
        return _each_listing(self.cfg, lambda sub, listing: self.http.get_json(
            f"https://oauth.reddit.com/r/{sub}/{listing}", params={"limit": self.cfg.per_listing_limit},
            headers=headers))

    def ping(self) -> str:
        self.token()
        return "ok"


def reddit_public(http: Http, settings: Settings) -> list[RawSignal]:
    cfg = settings.sources.reddit
    return _each_listing(cfg, lambda sub, listing: http.get_json(
        f"https://www.reddit.com/r/{sub}/{listing}.json", params={"limit": cfg.per_listing_limit, "raw_json": 1},
        headers={"User-Agent": _user_agent()}))


def apify_reddit(apify: Apify, settings: Settings) -> list[RawSignal]:
    cfg = settings.sources.reddit
    per_sub = settings.apify.reddit_items_per_subreddit  # paid per result: keep inside the free credit
    total = per_sub * len(cfg.subreddits)
    items = apify.run(settings.apify.reddit_actor, {
        "startUrls": [{"url": f"https://www.reddit.com/r/{s}/rising/"} for s in cfg.subreddits],
        "maxItems": total,
        "maxPostCount": per_sub,
        "skipComments": True,
    }, max_items=total)
    out = []
    for it in items:
        if pick(it, "dataType", default="post") != "post":
            continue
        url = pick(it, "url", "link", default="")
        sub = re.search(r"/r/([^/]+)/", url)
        out.append(RawSignal(
            source=SourceName.reddit,
            id=str(pick(it, "parsedId", "id", default=url)).removeprefix("t3_"),
            title=pick(it, "title", default=""), text=str(pick(it, "body", "text", default=""))[:500],
            url=url,
            community=str(pick(it, "parsedCommunityName", "communityName",
                               default=sub.group(1) if sub else "")).removeprefix("r/"),
            published_at=parse_dt(pick(it, "createdAt", "created_utc")),
            metrics={"score": num(pick(it, "upVotes", "score")),
                     "comments": num(pick(it, "numberOfComments", "num_comments"))},
        ))
    return _dedupe([s for s in out if s.id and s.title])


def reddit_chain(http: Http, apify: Apify, settings: Settings) -> FallbackChain:
    oauth = RedditOAuth(http, settings)
    providers = [
        ("reddit_oauth", oauth.fetch),
        ("reddit_public_json", lambda: reddit_public(http, settings)),
    ]
    if settings.apify.reddit_fallback:  # off by default: slow and costly per post
        providers.append(("apify", lambda: apify_reddit(apify, settings)))
    return FallbackChain("reddit", providers)
