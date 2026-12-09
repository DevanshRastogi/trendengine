"""Settings (config/settings.yaml) and secrets (environment / .env)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Persona(BaseModel):
    account: str = "AI + careers explainer account"
    audience: str = "early-career professionals curious about AI"
    voice: str = "direct and practical"
    avoid: list[str] = Field(default_factory=list)


class YouTubeCfg(BaseModel):
    enabled: bool = True
    region: str = "US"
    categories: list[int] = Field(default_factory=lambda: [28, 27])
    lookback_hours: int = 48
    max_search_queries: int = 12
    seed_queries: list[str] = Field(default_factory=list)


class RedditCfg(BaseModel):
    enabled: bool = True
    listings: list[str] = Field(default_factory=lambda: ["rising", "hot"])
    per_listing_limit: int = 25
    subreddits: list[str] = Field(default_factory=list)


class TrendsCfg(BaseModel):
    enabled: bool = True
    geos: list[str] = Field(default_factory=lambda: ["US"])
    enrich_top_clusters: int = 8


class SourcesCfg(BaseModel):
    youtube: YouTubeCfg = YouTubeCfg()
    reddit: RedditCfg = RedditCfg()
    trends: TrendsCfg = TrendsCfg()


class ApifyCfg(BaseModel):
    youtube_actor: str = "streamers~youtube-scraper"
    reddit_actor: str = "trudax~reddit-scraper-lite"
    trends_actor: str = "apify~google-trends-scraper"
    timeout_seconds: int = 420
    reddit_items_per_subreddit: int = 10
    reddit_fallback: bool = False


class LLMCfg(BaseModel):
    providers: list[str] = Field(default_factory=lambda: ["gemini", "groq"])
    gemini_model: str = "gemini-3.5-flash"
    gemini_embedding_model: str = "gemini-embedding-001"
    groq_model: str = "openai/gpt-oss-120b"
    max_calls_per_day: int = 60
    min_seconds_between_calls: float = 6
    temperature: float = 0.8


class PipelineCfg(BaseModel):
    shortlist_size: int = 5
    max_signals: int = 150
    rate_top_clusters: int = 30
    cluster_similarity: float = 0.90
    fuzzy_similarity: int = 62
    novelty_lookback_days: int = 30
    min_niche_fit: float = 5


class ScoringCfg(BaseModel):
    weights: dict[str, float] = Field(
        default_factory=lambda: {"velocity": 0.35, "emotion": 0.2, "niche_fit": 0.3, "format_fit": 0.15}
    )
    convergence_multiplier: dict[int, float] = Field(default_factory=lambda: {1: 1.0, 2: 1.4, 3: 1.8})
    lifecycle_multiplier: dict[str, float] = Field(
        default_factory=lambda: {"early": 1.2, "growing": 1.0, "peaked": 0.7}
    )
    early_hours: int = 48
    baseline_min_samples: int = 10


class PublishingCfg(BaseModel):
    slots: list[str] = Field(default_factory=lambda: ["13:00", "19:00", "21:00"])
    graph_version: str = "v23.0"
    container_poll_seconds: float = 10
    container_timeout_seconds: float = 600


class NotionCfg(BaseModel):
    api_version: str = "2022-06-28"


class FeedbackCfg(BaseModel):
    min_posts: int = 12
    learning_rate: float = 0.5
    auto_apply: bool = False


class PathsCfg(BaseModel):
    db: str = "state/trendengine.db"
    reports: str = "state/reports"


class Settings(BaseModel):
    timezone: str = "UTC"
    persona: Persona = Persona()
    sources: SourcesCfg = SourcesCfg()
    apify: ApifyCfg = ApifyCfg()
    llm: LLMCfg = LLMCfg()
    pipeline: PipelineCfg = PipelineCfg()
    scoring: ScoringCfg = ScoringCfg()
    publishing: PublishingCfg = PublishingCfg()
    notion: NotionCfg = NotionCfg()
    feedback: FeedbackCfg = FeedbackCfg()
    paths: PathsCfg = PathsCfg()

    def db_path(self) -> Path:
        p = Path(os.environ.get("TRENDENGINE_DB", self.paths.db))
        return p if p.is_absolute() else PROJECT_ROOT / p

    def reports_dir(self) -> Path:
        p = Path(os.environ.get("TRENDENGINE_REPORTS", self.paths.reports))
        return p if p.is_absolute() else PROJECT_ROOT / p

    def normalized_weights(self, override: dict[str, float] | None = None) -> dict[str, float]:
        w = dict(self.scoring.weights)
        if override:
            w.update({k: v for k, v in override.items() if k in w})
        total = sum(max(v, 0.0) for v in w.values()) or 1.0
        return {k: max(v, 0.0) / total for k, v in w.items()}


SECRET_KEYS = [
    "YOUTUBE_API_KEY",
    "REDDIT_CLIENT_ID",
    "REDDIT_CLIENT_SECRET",
    "REDDIT_USER_AGENT",
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "APIFY_TOKEN",
    "NOTION_TOKEN",
    "NOTION_PARENT_PAGE_ID",
    "NOTION_DATABASE_ID",
    "IG_ACCESS_TOKEN",
    "IG_USER_ID",
]


def secret(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or None


def load_settings(path: str | os.PathLike[str] | None = None) -> Settings:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    cfg_path = Path(path or os.environ.get("TRENDENGINE_SETTINGS", PROJECT_ROOT / "config" / "settings.yaml"))
    data: dict[str, Any] = {}
    if cfg_path.exists():
        data = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    return Settings.model_validate(data)
