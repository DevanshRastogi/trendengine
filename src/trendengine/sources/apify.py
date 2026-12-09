"""Minimal Apify client: run an actor synchronously and return its dataset items."""

from __future__ import annotations

import time
from typing import Any

from ..core.config import secret
from ..core.http import Http
from .base import SkipProvider

API = "https://api.apify.com/v2"


class Apify:
    def __init__(self, http: Http, timeout_seconds: int = 120):
        self.http = http
        self.timeout = timeout_seconds

    @property
    def token(self) -> str:
        tok = secret("APIFY_TOKEN")
        if not tok:
            raise SkipProvider("APIFY_TOKEN not set")
        return tok

    def run(self, actor: str, actor_input: dict[str, Any], max_items: int = 100) -> list[dict[str, Any]]:
        """Start the actor, long-poll until it finishes, then read its dataset.

        Scrapers routinely take 2+ minutes, longer than the synchronous endpoint allows.
        """
        auth = {"Authorization": f"Bearer {self.token}"}
        run = self.http.post_json(f"{API}/acts/{actor}/runs", params={"timeout": self.timeout},
                                  headers=auth, json=actor_input, timeout=60)["data"]
        deadline = time.monotonic() + self.timeout + 90
        while run["status"] in ("READY", "RUNNING") and time.monotonic() < deadline:
            run = self.http.get_json(f"{API}/actor-runs/{run['id']}", params={"waitForFinish": 60},
                                     headers=auth, timeout=90)["data"]
        # a timed-out run keeps what it scraped so far: use it rather than waste the credit spent
        if run["status"] not in ("SUCCEEDED", "TIMED-OUT"):
            raise RuntimeError(f"Apify actor {actor} run {run['id']} ended {run['status']}")
        items = self.http.get_json(f"{API}/datasets/{run['defaultDatasetId']}/items",
                                   params={"limit": max_items, "clean": "true"}, headers=auth, timeout=60)
        return items if isinstance(items, list) else []

    def me(self) -> dict[str, Any]:
        return self.http.get_json(f"{API}/users/me", headers={"Authorization": f"Bearer {self.token}"})


def pick(d: dict[str, Any], *keys: str, default: Any = None) -> Any:
    """Actors rename fields between versions; take the first key that exists."""
    for k in keys:
        if k in d and d[k] not in (None, ""):
            return d[k]
    return default


def num(v: Any) -> float:
    if v is None:
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).replace(",", "").replace("+", "").strip().upper()
    mult = 1.0
    if s.endswith("K"):
        mult, s = 1e3, s[:-1]
    elif s.endswith("M"):
        mult, s = 1e6, s[:-1]
    elif s.endswith("B"):
        mult, s = 1e9, s[:-1]
    try:
        return float(s) * mult
    except ValueError:
        return 0.0
