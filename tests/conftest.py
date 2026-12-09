from __future__ import annotations

import json
from typing import Callable

import httpx
import pytest

from trendengine.core.config import Settings, load_settings
from trendengine.core.http import Http
from trendengine.core.store import Store


@pytest.fixture
def settings(tmp_path, monkeypatch) -> Settings:
    s = load_settings()
    monkeypatch.setenv("TRENDENGINE_REPORTS", str(tmp_path / "reports"))
    monkeypatch.setenv("TRENDENGINE_DB", str(tmp_path / "state.db"))
    return s


@pytest.fixture
def store() -> Store:
    return Store(":memory:")


Handler = Callable[[httpx.Request], httpx.Response]


def mock_http(handler: Handler) -> Http:
    return Http(transport=httpx.MockTransport(handler), retries=0)


def jresp(data, status: int = 200) -> httpx.Response:
    return httpx.Response(status, content=json.dumps(data), headers={"content-type": "application/json"})
