"""Google Trends: trending-now RSS (primary) -> Apify (fallback), plus 7-day interest enrichment."""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET

from ..core.config import Settings
from ..core.http import Http
from ..core.models import RawSignal, SourceName
from ..core.timeutil import parse_dt
from .apify import Apify, num, pick
from .base import FallbackChain

RSS = "https://trends.google.com/trending/rss"
HT = "{https://trends.google.com/trending/rss}"


def parse_rss(xml_text: str, geo: str) -> list[RawSignal]:
    root = ET.fromstring(xml_text)
    out = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        if not title:
            continue
        news = item.find(f"{HT}news_item")
        url = news.findtext(f"{HT}news_item_url") if news is not None else ""
        snippet = news.findtext(f"{HT}news_item_title") if news is not None else ""
        out.append(RawSignal(
            source=SourceName.trends,
            id=f"{geo}:{hashlib.sha1(title.lower().encode()).hexdigest()[:10]}",
            title=title,
            text=snippet or "",
            url=url or f"https://trends.google.com/trends/explore?q={title.replace(' ', '+')}&geo={geo}",
            community=geo,
            published_at=parse_dt(item.findtext("pubDate")),
            metrics={"traffic": num(item.findtext(f"{HT}approx_traffic"))},
        ))
    return out


def trends_rss(http: Http, settings: Settings) -> list[RawSignal]:
    out: list[RawSignal] = []
    for geo in settings.sources.trends.geos:
        resp = http.request("GET", RSS, params={"geo": geo})
        out += parse_rss(resp.text, geo)
    return out


def apify_trending(apify: Apify, settings: Settings) -> list[RawSignal]:
    out: list[RawSignal] = []
    for geo in settings.sources.trends.geos:
        items = apify.run(settings.apify.trends_actor, {
            "isPublic": False, "searchTerms": [], "geo": geo, "timeRange": "now 1-d",
            "outputAsISODate": True, "isMultiple": False, "viewedFrom": geo.lower(),
            "skipDebugScreen": True, "trendingSearches": True,
        }, max_items=40)
        for it in items:
            title = pick(it, "title", "query", "searchTerm", default="")
            if isinstance(title, dict):
                title = title.get("query", "")
            if not title:
                continue
            out.append(RawSignal(
                source=SourceName.trends, id=f"{geo}:{hashlib.sha1(str(title).lower().encode()).hexdigest()[:10]}",
                title=str(title), community=geo,
                url=f"https://trends.google.com/trends/explore?q={str(title).replace(' ', '+')}&geo={geo}",
                metrics={"traffic": num(pick(it, "formattedTraffic", "traffic", "searchVolume"))},
            ))
    return out


def trends_chain(http: Http, apify: Apify, settings: Settings) -> FallbackChain:
    return FallbackChain("trends", [
        ("trends_rss", lambda: trends_rss(http, settings)),
        ("apify", lambda: apify_trending(apify, settings)),
    ])


def slope(values: list[float]) -> float:
    """Least-squares slope of a series, normalised by its mean (so +0.1 = growing ~10%/step)."""
    n = len(values)
    if n < 3:
        return 0.0
    xs = range(n)
    mx, my = (n - 1) / 2, sum(values) / n
    den = sum((x - mx) ** 2 for x in xs) or 1.0
    b = sum((x - mx) * (y - my) for x, y in zip(xs, values)) / den
    return b / (my or 1.0)


def interest_slopes(apify: Apify, settings: Settings, terms: list[str]) -> dict[str, float]:
    """7-day interest for each term via Apify. Missing/failed terms are simply absent."""
    if not terms:
        return {}
    geo = settings.sources.trends.geos[0] if settings.sources.trends.geos else ""
    items = apify.run(settings.apify.trends_actor, {
        "searchTerms": terms, "timeRange": "now 7-d", "geo": geo, "isMultiple": False,
        "outputAsISODate": True, "skipDebugScreen": True,
    }, max_items=len(terms) * 2)
    result: dict[str, float] = {}
    for it in items:
        term = pick(it, "searchTerm", "inputUrlOrTerm", default="")
        timeline = pick(it, "interestOverTime_timelineData", "interestOverTime", default=[]) or []
        values = []
        for point in timeline:
            v = point.get("value") if isinstance(point, dict) else None
            if isinstance(v, list) and v:
                v = v[0]
            if v is not None:
                values.append(num(v))
        if term and values:
            result[str(term)] = slope(values)
    return result
