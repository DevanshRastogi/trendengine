"""SQLite state: signal history (baselines), ideas, post metrics, caches, LLM usage."""

from __future__ import annotations

import json
import math
import sqlite3
import statistics
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from .models import RawSignal

SCHEMA = """
CREATE TABLE IF NOT EXISTS signals (
  key TEXT NOT NULL, run_date TEXT NOT NULL, source TEXT NOT NULL, community TEXT,
  title TEXT, url TEXT, log_velocity REAL, collected_at TEXT,
  PRIMARY KEY (key, run_date)
);
CREATE TABLE IF NOT EXISTS ideas (
  idea_id TEXT PRIMARY KEY, run_date TEXT, label TEXT, score_json TEXT, draft_json TEXT,
  status TEXT DEFAULT 'shortlisted', notion_page_id TEXT, embedding TEXT
);
CREATE TABLE IF NOT EXISTS post_metrics (
  idea_id TEXT, media_id TEXT, fetched_at TEXT, metrics_json TEXT,
  PRIMARY KEY (idea_id, media_id)
);
CREATE TABLE IF NOT EXISTS cache (k TEXT PRIMARY KEY, v TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS llm_usage (day TEXT, provider TEXT, calls INTEGER, PRIMARY KEY (day, provider));
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    # ---- signals & baselines --------------------------------------------------------
    def save_signals(self, run_date: str, signals: Iterable[RawSignal]) -> None:
        rows = [
            (s.key, run_date, s.source.value, s.community, s.title, s.url,
             math.log1p(max(s.velocity(), 0.0)), s.collected_at.isoformat())
            for s in signals
        ]
        self.db.executemany("INSERT OR REPLACE INTO signals VALUES (?,?,?,?,?,?,?,?)", rows)
        self.db.commit()

    def baseline(self, source: str, community: str | None, before: str, days: int = 30) -> list[float]:
        start = (datetime.fromisoformat(before) - timedelta(days=days)).date().isoformat()
        q = "SELECT log_velocity FROM signals WHERE source=? AND run_date<? AND run_date>=?"
        args: list[Any] = [source, before, start]
        if community:
            q += " AND community=?"
            args.append(community)
        return [r[0] for r in self.db.execute(q, args)]

    def baseline_stats(self, source: str, community: str | None, before: str, min_samples: int):
        vals = self.baseline(source, community, before)
        if len(vals) < min_samples and community:
            vals = self.baseline(source, None, before)  # fall back to whole-source baseline
        if len(vals) < min_samples:
            return None
        return statistics.fmean(vals), (statistics.pstdev(vals) or 1.0)

    def prune(self, keep_days: int = 45) -> None:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=keep_days)).date().isoformat()
        self.db.execute("DELETE FROM signals WHERE run_date<?", (cutoff,))
        self.db.execute("DELETE FROM cache WHERE created_at<?", (cutoff,))
        self.db.commit()

    # ---- ideas -------------------------------------------------------------------------
    def save_idea(self, idea_id: str, run_date: str, label: str, score: dict, draft: dict | None,
                  embedding: list[float] | None = None) -> None:
        existing = self.get_idea(idea_id)
        self.db.execute(
            """INSERT INTO ideas (idea_id, run_date, label, score_json, draft_json, status, notion_page_id, embedding)
               VALUES (?,?,?,?,?,?,?,?)
               ON CONFLICT(idea_id) DO UPDATE SET label=excluded.label, score_json=excluded.score_json,
                 draft_json=COALESCE(excluded.draft_json, ideas.draft_json),
                 embedding=COALESCE(excluded.embedding, ideas.embedding)""",
            (idea_id, run_date if not existing else existing["run_date"], label, json.dumps(score),
             json.dumps(draft) if draft else None, "shortlisted", None,
             json.dumps(embedding) if embedding else None),
        )
        self.db.commit()

    def get_idea(self, idea_id: str) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM ideas WHERE idea_id=?", (idea_id,)).fetchone()

    def set_idea_page(self, idea_id: str, page_id: str) -> None:
        self.db.execute("UPDATE ideas SET notion_page_id=? WHERE idea_id=?", (page_id, idea_id))
        self.db.commit()

    def recent_ideas(self, days: int, before: str) -> list[sqlite3.Row]:
        start = (datetime.fromisoformat(before) - timedelta(days=days)).date().isoformat()
        return list(self.db.execute(
            "SELECT * FROM ideas WHERE run_date>=? AND run_date<?", (start, before)))

    # ---- post metrics --------------------------------------------------------------------
    def save_metrics(self, idea_id: str, media_id: str, metrics: dict) -> None:
        self.db.execute("INSERT OR REPLACE INTO post_metrics VALUES (?,?,?,?)",
                        (idea_id, media_id, _now(), json.dumps(metrics)))
        self.db.commit()

    def metrics_with_scores(self) -> list[tuple[dict, dict]]:
        rows = self.db.execute(
            """SELECT p.metrics_json, i.score_json FROM post_metrics p JOIN ideas i ON i.idea_id=p.idea_id""")
        return [(json.loads(r[0]), json.loads(r[1])) for r in rows]

    # ---- cache / kv --------------------------------------------------------------------
    def cache_get(self, k: str) -> Any | None:
        row = self.db.execute("SELECT v FROM cache WHERE k=?", (k,)).fetchone()
        return json.loads(row[0]) if row else None

    def cache_set(self, k: str, v: Any) -> None:
        self.db.execute("INSERT OR REPLACE INTO cache VALUES (?,?,?)", (k, json.dumps(v, default=str), _now()))
        self.db.commit()

    def kv_get(self, k: str) -> Any | None:
        row = self.db.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return json.loads(row[0]) if row else None

    def kv_set(self, k: str, v: Any) -> None:
        self.db.execute("INSERT OR REPLACE INTO kv VALUES (?,?)", (k, json.dumps(v)))
        self.db.commit()

    # ---- llm budget --------------------------------------------------------------------
    def llm_calls_today(self, day: str) -> int:
        row = self.db.execute("SELECT COALESCE(SUM(calls),0) FROM llm_usage WHERE day=?", (day,)).fetchone()
        return int(row[0])

    def record_llm_call(self, day: str, provider: str) -> None:
        self.db.execute(
            """INSERT INTO llm_usage VALUES (?,?,1)
               ON CONFLICT(day, provider) DO UPDATE SET calls=calls+1""", (day, provider))
        self.db.commit()
