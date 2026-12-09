"""Helpers for `trendengine init`: which keys to ask for, and writing them into .env."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class KeySpec:
    name: str
    where: str
    required: bool = False
    secret: bool = True


KEYS = [
    KeySpec("GEMINI_API_KEY", "aistudio.google.com/apikey -> Create API key (main AI writer, free)", True),
    KeySpec("GROQ_API_KEY", "console.groq.com/keys -> Create API key (backup AI writer, free)", True),
    KeySpec("YOUTUBE_API_KEY", "console.cloud.google.com -> enable 'YouTube Data API v3' -> Credentials -> API key", True),
    KeySpec("NOTION_TOKEN", "Notion Settings -> Connections -> + New connection -> ••• -> copy API token", True),
    KeySpec("NOTION_PARENT_PAGE_ID", "link of a Notion page shared with your connection (paste the whole link)",
            True, secret=False),
    KeySpec("APIFY_TOKEN", "console.apify.com -> Settings -> API & Integrations (optional backup scrapers)"),
    KeySpec("REDDIT_CLIENT_ID", "reddit.com/prefs/apps -> create app, type 'script' (optional)", secret=False),
    KeySpec("REDDIT_CLIENT_SECRET", "the 'secret' of that Reddit app (optional)"),
    KeySpec("IG_ACCESS_TOKEN", "developers.facebook.com -> Instagram -> API setup with Instagram login (optional, "
                               "only for auto-posting)"),
]


def parse_notion_id(text: str) -> str | None:
    """Accept a Notion page id or a full page link and return the 32-character id."""
    # take the END of the last hex run: a title like "Page-<id>" puts hex letters ("e") right before the id
    found = re.findall(r"[0-9a-f]{32,}", text.replace("-", "").lower())
    return found[-1][-32:] if found else None


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^([A-Z0-9_]+)=(.*)$", line.strip())
            if m:
                values[m.group(1)] = m.group(2).strip()
    return values


def write_env(path: Path, template: Path, values: dict[str, str]) -> None:
    """Fill the template's KEY= lines with values; keep comments; append keys the template lacks."""
    lines = template.read_text(encoding="utf-8").splitlines() if template.exists() else []
    seen: set[str] = set()
    out = []
    for line in lines:
        m = re.match(r"^(#\s*)?([A-Z0-9_]+)=", line)
        if m and not m.group(1) and m.group(2) in values:
            key = m.group(2)
            out.append(f"{key}={values[key]}")
            seen.add(key)
        else:
            out.append(line)
    out += [f"{k}={v}" for k, v in values.items() if k not in seen]
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
