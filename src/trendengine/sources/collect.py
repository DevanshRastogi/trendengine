"""Run every enabled source chain (or the offline fixtures) and record what happened."""

from __future__ import annotations

import json
from datetime import timedelta
from importlib import resources

from ..core.config import Settings
from ..core.http import Http
from ..core.models import RawSignal, RunReport, SourceName, utcnow
from .apify import Apify
from .base import FallbackChain
from .reddit import reddit_chain
from .trends import trends_chain
from .youtube import youtube_chain


def load_fixture_signals() -> list[RawSignal]:
    raw = json.loads(resources.files("trendengine.fixtures").joinpath("signals.json").read_text(encoding="utf-8"))
    now = utcnow()
    out = []
    for s in raw["signals"]:
        src = SourceName(s["source"])
        url = {
            SourceName.youtube: f"https://www.youtube.com/watch?v={s['id']}",
            SourceName.reddit: f"https://www.reddit.com/r/{s['community']}/comments/{s['id']}",
            SourceName.trends: f"https://trends.google.com/trends/explore?q={s['title'].replace(' ', '+')}",
        }[src]
        out.append(RawSignal(
            source=src, id=s["id"], title=s["title"], community=s["community"], url=url,
            published_at=now - timedelta(hours=s["hours_ago"]), metrics=s["metrics"], provider="fixture",
        ))
    return out


def build_chains(http: Http, apify: Apify, settings: Settings) -> list[FallbackChain]:
    chains = []
    if settings.sources.youtube.enabled:
        chains.append(youtube_chain(http, apify, settings))
    if settings.sources.reddit.enabled:
        chains.append(reddit_chain(http, apify, settings))
    if settings.sources.trends.enabled:
        chains.append(trends_chain(http, apify, settings))
    return chains


def collect(settings: Settings, http: Http, apify: Apify, report: RunReport,
            offline: bool = False) -> list[RawSignal]:
    if offline:
        signals = load_fixture_signals()
        for src in SourceName:
            report.signals[src.value] = sum(1 for s in signals if s.source is src)
            report.providers_used[src.value] = "fixture"
        return signals

    signals: list[RawSignal] = []
    for chain in build_chains(http, apify, settings):
        res = chain.run()
        signals += res.signals
        report.signals[res.source] = len(res.signals)
        report.providers_used[res.source] = res.provider or "none"
        if res.errors:
            # degraded = the primary failed (or everything did); the run continues either way
            report.degraded[res.source] = "; ".join(f"{k}: {v}" for k, v in res.errors.items())
    return signals
