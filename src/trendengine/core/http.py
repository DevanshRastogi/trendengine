"""Shared HTTP client: retries with backoff on 429/5xx, injectable transport for tests."""

from __future__ import annotations

import time
from typing import Any

import httpx

RETRY_STATUS = {429, 500, 502, 503, 504}


class HttpError(RuntimeError):
    def __init__(self, status: int, url: str, body: str):
        # never echo query strings: they can contain API keys
        if body.lstrip().startswith("<"):
            body = "(HTML page; blocked or not an API response)"
        super().__init__(f"HTTP {status} from {url.split('?')[0]}: {body[:300]}")
        self.status = status


class Http:
    def __init__(self, transport: httpx.BaseTransport | None = None, timeout: float = 30.0,
                 retries: int = 3, backoff: float = 2.0, user_agent: str = "trendengine/0.1"):
        self.client = httpx.Client(transport=transport, timeout=timeout,
                                   headers={"User-Agent": user_agent}, follow_redirects=True)
        self.retries = retries
        self.backoff = backoff

    def request(self, method: str, url: str, **kw: Any) -> httpx.Response:
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                resp = self.client.request(method, url, **kw)
            except httpx.TransportError as e:
                last = e
            else:
                if resp.status_code < 400:
                    return resp
                if resp.status_code not in RETRY_STATUS or attempt == self.retries:
                    raise HttpError(resp.status_code, str(resp.request.url), resp.text)
                last = HttpError(resp.status_code, str(resp.request.url), resp.text)
                retry_after = resp.headers.get("retry-after")
                if retry_after and retry_after.isdigit():
                    time.sleep(min(int(retry_after), 60))
                    continue
            if attempt < self.retries:
                time.sleep(self.backoff * (2 ** attempt))
        raise last or RuntimeError("request failed")

    def get_json(self, url: str, **kw: Any) -> Any:
        return self.request("GET", url, **kw).json()

    def post_json(self, url: str, **kw: Any) -> Any:
        return self.request("POST", url, **kw).json()

    def patch_json(self, url: str, **kw: Any) -> Any:
        return self.request("PATCH", url, **kw).json()
