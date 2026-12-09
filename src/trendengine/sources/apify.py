"""Minimal Apify client: run an actor synchronously and return its dataset items."""

from __future__ import annotations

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
        url = f"{API}/acts/{actor}/run-sync-get-dataset-items"
        items = self.http.post_json(
            url,
            params={"timeout": self.timeout, "limit": max_items, "clean": "true"},
            headers={"Authorization": f"Bearer {self.token}"},
            json=actor_input,
            timeout=self.timeout + 30,
        )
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
