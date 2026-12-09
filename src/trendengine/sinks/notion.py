"""Notion as the review UI and the posting queue (REST API, no SDK)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, time as dtime
from typing import Any, Iterator
from zoneinfo import ZoneInfo

from ..core.config import Settings, secret
from ..core.http import Http
from ..core.models import Draft, ScoredIdea, utcnow
from ..core.timeutil import parse_dt

API = "https://api.notion.com/v1"
STATUSES = ["New", "Approved", "Scheduled", "Posted", "Rejected", "Failed"]
METRICS = ["Views", "Reach", "Saves", "Shares", "Likes", "Comments"]


class NotionNotConfigured(RuntimeError):
    pass


def rt(text: str, link: str | None = None) -> list[dict]:
    """Rich text, split into Notion's 2000-character segments."""
    text = text or ""
    chunks = [text[i:i + 1900] for i in range(0, len(text), 1900)] or [""]
    return [{"type": "text", "text": {"content": c, **({"link": {"url": link}} if link else {})}} for c in chunks]


def plain(prop: dict | None) -> str:
    if not prop:
        return ""
    items = prop.get(prop.get("type", ""), [])
    if isinstance(items, list):
        return "".join(i.get("plain_text", "") for i in items)
    return str(items or "")


def _block(kind: str, text: str, **extra: Any) -> dict:
    return {"object": "block", "type": kind, kind: {"rich_text": rt(text), **extra}}


def database_schema() -> dict:
    sel = lambda names: {"select": {"options": [{"name": n} for n in names]}}  # noqa: E731
    props: dict[str, Any] = {
        "Topic": {"title": {}},
        "Status": sel(STATUSES),
        "Score": {"number": {"format": "number"}},
        "Why it scored": {"rich_text": {}},
        "Idea ID": {"rich_text": {}},
        "Run date": {"date": {}},
        "Lifecycle": sel(["early", "growing", "peaked"]),
        "Platforms": {"multi_select": {"options": [{"name": n} for n in ("youtube", "reddit", "trends")]}},
        "Hook": {"rich_text": {}},
        "Alt hooks": {"rich_text": {}},
        "Format": sel(["Reel", "Carousel", "Image"]),
        "Caption": {"rich_text": {}},
        "Sources": {"rich_text": {}},
        "Publish at": {"date": {}},
        "Final media": {"files": {}},
        "IG media ID": {"rich_text": {}},
        "IG permalink": {"url": {}},
        "Engine note": {"rich_text": {}},
        "Metrics updated": {"date": {}},
    }
    props.update({m: {"number": {"format": "number"}} for m in METRICS})
    return props


@dataclass
class QueuedPost:
    page_id: str
    topic: str
    idea_id: str
    format: str
    caption: str
    media_urls: list[str]
    publish_at: datetime | None


class Notion:
    def __init__(self, http: Http, settings: Settings):
        self.http = http
        self.settings = settings

    # ---- plumbing -------------------------------------------------------------------
    def _headers(self) -> dict[str, str]:
        tok = secret("NOTION_TOKEN")
        if not tok:
            raise NotionNotConfigured("NOTION_TOKEN not set")
        return {"Authorization": f"Bearer {tok}", "Notion-Version": self.settings.notion.api_version}

    @property
    def db_id(self) -> str:
        db = secret("NOTION_DATABASE_ID")
        if not db:
            raise NotionNotConfigured("NOTION_DATABASE_ID not set (run `trendengine notion-init`)")
        return db

    def _query(self, flt: dict) -> Iterator[dict]:
        body: dict[str, Any] = {"filter": flt, "page_size": 100}
        while True:
            data = self.http.post_json(f"{API}/databases/{self.db_id}/query", headers=self._headers(), json=body)
            yield from data.get("results", [])
            if not data.get("has_more"):
                return
            body["start_cursor"] = data["next_cursor"]

    def update(self, page_id: str, props: dict) -> None:
        self.http.patch_json(f"{API}/pages/{page_id}", headers=self._headers(), json={"properties": props})

    def note(self, page_id: str, text: str, status: str | None = None) -> None:
        props: dict[str, Any] = {"Engine note": {"rich_text": rt(text[:1900])}}
        if status:
            props["Status"] = {"select": {"name": status}}
        self.update(page_id, props)

    def ping(self) -> str:
        me = self.http.get_json(f"{API}/users/me", headers=self._headers())
        return f"ok ({me.get('name') or me.get('type', 'bot')})"

    # ---- setup --------------------------------------------------------------------------
    def create_database(self, parent_page_id: str, title: str = "Content Ideas") -> str:
        data = self.http.post_json(f"{API}/databases", headers=self._headers(), json={
            "parent": {"type": "page_id", "page_id": parent_page_id},
            "title": rt(title),
            "properties": database_schema(),
        })
        return data["id"]

    # ---- ideas ------------------------------------------------------------------------------
    def find_page(self, idea_id: str) -> dict | None:
        for page in self._query({"property": "Idea ID", "rich_text": {"equals": idea_id}}):
            return page
        return None

    def upsert_idea(self, idea: ScoredIdea, draft: Draft | None, run_date: str) -> str:
        score_props = {
            "Score": {"number": idea.score.total},
            "Why it scored": {"rich_text": rt(idea.score.why)},
            "Lifecycle": {"select": {"name": idea.score.lifecycle}},
            "Platforms": {"multi_select": [{"name": s.value} for s in sorted(idea.cluster.sources, key=lambda s: s.value)]},
        }
        existing = self.find_page(idea.idea_id)
        if existing:
            # never overwrite what you may have edited (hook, caption, status); refresh the score only
            self.update(existing["id"], score_props)
            return existing["id"]
        props = {
            "Topic": {"title": rt(idea.label)},
            "Status": {"select": {"name": "New"}},
            "Idea ID": {"rich_text": rt(idea.idea_id)},
            "Run date": {"date": {"start": run_date}},
            "Format": {"select": {"name": "Reel"}},
            "Sources": {"rich_text": [seg for i, u in enumerate(idea.source_urls())
                                      for seg in rt(f"[{i + 1}] ", u)]},
            **score_props,
        }
        if draft:
            w = draft.writeup
            props["Hook"] = {"rich_text": rt(draft.best_hook.text)}
            props["Alt hooks"] = {"rich_text": rt("\n".join(h.text for h in draft.hooks[1:4]))}
            props["Caption"] = {"rich_text": rt(w.caption + "\n\n" + " ".join(f"#{h}" for h in w.hashtags))}
        page = self.http.post_json(f"{API}/pages", headers=self._headers(), json={
            "parent": {"database_id": self.db_id},
            "properties": props,
            "children": self.page_body(idea, draft)[:100],
        })
        return page["id"]

    @staticmethod
    def page_body(idea: ScoredIdea, draft: Draft | None) -> list[dict]:
        blocks = [_block("callout", f"Why it scored: {idea.score.why}", icon={"emoji": "📈"})]
        if draft:
            w = draft.writeup
            blocks.append(_block("heading_2", "Hooks (judge-ranked)"))
            blocks += [_block("numbered_list_item", f"{h.text}  [{h.archetype} · {h.judge_score} · on screen: "
                                                    f"{h.on_screen_text}]") for h in draft.hooks]
            blocks.append(_block("heading_2", f"Script ({draft.word_count()} words) - angle: {draft.angle}"))
            blocks += [_block("paragraph", f"{b.beat.upper()}: {b.line}") for b in w.script]
            blocks.append(_block("heading_2", "Storyboard"))
            header = ["t", "dur", "shot", "visual", "on-screen text", "b-roll / sfx"]
            rows = [header] + [[f"{s.t:.1f}", f"{s.duration:.1f}", s.shot_type, s.visual, s.on_screen_text,
                                ", ".join(s.broll_terms) + (f" · {s.sfx}" if s.sfx else "")]
                               for s in w.storyboard[:60]]
            blocks.append({"object": "block", "type": "table", "table": {
                "table_width": len(header), "has_column_header": True, "has_row_header": False,
                "children": [{"object": "block", "type": "table_row",
                              "table_row": {"cells": [rt(c) for c in r]}} for r in rows]}})
            blocks.append(_block("heading_2", "Carousel version"))
            blocks += [_block("numbered_list_item", slide) for slide in w.carousel]
            blocks.append(_block("heading_2", "Claims to verify before recording"))
            blocks += [{"object": "block", "type": "to_do", "to_do": {
                "rich_text": rt(c.claim) + (rt("  source", c.source_url) if c.source_url else []), "checked": False}}
                for c in w.claims_to_verify]
        blocks.append(_block("heading_2", "Sources"))
        blocks += [{"object": "block", "type": "bulleted_list_item", "bulleted_list_item": {
            "rich_text": rt(s.title, s.url or None) + rt(f"  ({s.source.value}/{s.community})")}}
            for s in sorted(idea.cluster.signals, key=lambda s: -s.velocity())[:10]]
        return blocks

    # ---- queue -----------------------------------------------------------------------------
    def schedule_approved(self, now: datetime | None = None) -> list[str]:
        """Approved -> Scheduled, assigning the next free publishing slot when Publish at is empty."""
        now = now or utcnow()
        taken = {self._slot_key(p) for p in self._query({"property": "Status", "select": {"equals": "Scheduled"}})}
        moved = []
        for page in self._query({"property": "Status", "select": {"equals": "Approved"}}):
            when = parse_dt(((page["properties"].get("Publish at") or {}).get("date") or {}).get("start"))
            if when is None:
                when = self.next_slot(now, taken)
            taken.add(when.strftime("%Y-%m-%dT%H"))
            self.update(page["id"], {"Status": {"select": {"name": "Scheduled"}},
                                     "Publish at": {"date": {"start": when.isoformat()}}})
            moved.append(page["id"])
        return moved

    @staticmethod
    def _slot_key(page: dict) -> str:
        when = parse_dt(((page["properties"].get("Publish at") or {}).get("date") or {}).get("start"))
        return when.strftime("%Y-%m-%dT%H") if when else ""

    def next_slot(self, now: datetime, taken: set[str]) -> datetime:
        tz = ZoneInfo(self.settings.timezone)
        local_now = now.astimezone(tz)
        slots = sorted(dtime.fromisoformat(s) for s in self.settings.publishing.slots)
        for day in range(0, 60):
            d = local_now.date() + timedelta(days=day)
            for s in slots:
                cand = datetime.combine(d, s, tzinfo=tz)
                if cand <= local_now + timedelta(minutes=30):
                    continue
                if cand.astimezone(now.tzinfo).strftime("%Y-%m-%dT%H") in taken or \
                        cand.strftime("%Y-%m-%dT%H") in taken:
                    continue
                return cand
        return local_now + timedelta(days=1)

    def due_posts(self, now: datetime | None = None) -> list[QueuedPost]:
        now = now or utcnow()
        out = []
        for page in self._query({"and": [
            {"property": "Status", "select": {"equals": "Scheduled"}},
            {"property": "Publish at", "date": {"on_or_before": now.isoformat()}},
        ]}):
            p = page["properties"]
            files = (p.get("Final media") or {}).get("files", [])
            urls = [f.get("file", {}).get("url") or f.get("external", {}).get("url") for f in files]
            out.append(QueuedPost(
                page_id=page["id"], topic=plain(p.get("Topic")), idea_id=plain(p.get("Idea ID")),
                format=((p.get("Format") or {}).get("select") or {}).get("name", "Reel"),
                caption=plain(p.get("Caption")), media_urls=[u for u in urls if u],
                publish_at=parse_dt(((p.get("Publish at") or {}).get("date") or {}).get("start")),
            ))
        return out

    def mark_posted(self, page_id: str, media_id: str, permalink: str) -> None:
        self.update(page_id, {"Status": {"select": {"name": "Posted"}},
                              "IG media ID": {"rich_text": rt(media_id)},
                              "IG permalink": {"url": permalink or None},
                              "Engine note": {"rich_text": rt(f"Published {utcnow():%Y-%m-%d %H:%M} UTC")}})

    def posted(self) -> list[tuple[str, str, str]]:
        """(page_id, idea_id, media_id) for every posted item."""
        out = []
        for page in self._query({"property": "Status", "select": {"equals": "Posted"}}):
            p = page["properties"]
            mid = plain(p.get("IG media ID"))
            if mid:
                out.append((page["id"], plain(p.get("Idea ID")), mid))
        return out

    def set_metrics(self, page_id: str, metrics: dict[str, float]) -> None:
        props: dict[str, Any] = {m: {"number": metrics.get(m.lower())} for m in METRICS if m.lower() in metrics}
        props["Metrics updated"] = {"date": {"start": utcnow().date().isoformat()}}
        self.update(page_id, props)
