"""Typed records that flow between pipeline stages."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, Field


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class SourceName(str, Enum):
    youtube = "youtube"
    reddit = "reddit"
    trends = "trends"


class RawSignal(BaseModel):
    """One item observed on one platform (a video, a post, a trending search)."""

    source: SourceName
    id: str
    title: str
    url: str = ""
    text: str = ""
    community: str = ""  # channel, subreddit or geo
    published_at: datetime | None = None
    collected_at: datetime = Field(default_factory=utcnow)
    metrics: dict[str, float] = Field(default_factory=dict)
    provider: str = ""  # which adapter in the fallback chain produced it

    @property
    def key(self) -> str:
        return f"{self.source.value}:{self.id}"

    def age_hours(self, now: datetime | None = None) -> float:
        if not self.published_at:
            return 24.0
        now = now or utcnow()
        return max((now - self.published_at).total_seconds() / 3600, 0.25)

    def velocity(self, now: datetime | None = None) -> float:
        """Platform-native growth per hour."""
        m = self.metrics
        h = self.age_hours(now)
        if self.source is SourceName.youtube:
            return m.get("views", 0) / h
        if self.source is SourceName.reddit:
            return (m.get("score", 0) + 2 * m.get("comments", 0)) / h
        return m.get("traffic", 0) / 24.0  # trends traffic is roughly per day


class TopicCluster(BaseModel):
    id: str
    label: str
    signals: list[RawSignal]
    trend_slope: float | None = None  # 7-day Google Trends slope, if enriched

    @property
    def sources(self) -> set[SourceName]:
        return {s.source for s in self.signals}

    @staticmethod
    def make_id(label: str) -> str:
        norm = " ".join(sorted(set(label.lower().split())))
        return hashlib.sha1(norm.encode()).hexdigest()[:12]


class ClusterRating(BaseModel):
    """What the LLM says about a cluster in the batched rating call."""

    index: int
    label: str
    search_term: str = ""
    niche_fit: float = Field(ge=0, le=10)
    format_fit: float = Field(ge=0, le=10)
    emotion: dict[str, float] = Field(default_factory=dict)  # fear, money, status, curiosity, controversy (0-10)
    reject: bool = False
    reason: str = ""


class RatingBatch(BaseModel):
    ratings: list[ClusterRating]


class ScoreBreakdown(BaseModel):
    velocity: float = 0
    emotion: float = 0
    niche_fit: float = 0
    format_fit: float = 0
    novelty: float = 1
    convergence: int = 1
    lifecycle: str = "growing"
    total: float = 0  # 0-100
    why: str = ""

    def factors(self) -> dict[str, float]:
        return {
            "velocity": self.velocity,
            "emotion": self.emotion,
            "niche_fit": self.niche_fit,
            "format_fit": self.format_fit,
            "novelty": self.novelty,
            "convergence": float(self.convergence),
        }


class ScoredIdea(BaseModel):
    idea_id: str
    label: str
    cluster: TopicCluster
    score: ScoreBreakdown
    rating_reason: str = ""

    def source_urls(self, limit: int = 6) -> list[str]:
        seen: list[str] = []
        for s in sorted(self.cluster.signals, key=lambda s: -s.velocity()):
            if s.url and s.url not in seen:
                seen.append(s.url)
        return seen[:limit]


# ---- drafts -------------------------------------------------------------------------


class Hook(BaseModel):
    text: str
    archetype: str = ""
    on_screen_text: str = ""
    judge_score: float | None = None


class Ideation(BaseModel):
    angles: list[str]
    chosen_angle: str
    hooks: list[Hook]


class HookVerdict(BaseModel):
    index: int
    score: float = Field(ge=0, le=10)
    note: str = ""


class JudgeResult(BaseModel):
    verdicts: list[HookVerdict]


class ScriptBeat(BaseModel):
    beat: str  # hook, context, point, payoff, cta
    line: str
    source_url: str = ""


class Shot(BaseModel):
    t: float  # seconds from start
    duration: float
    shot_type: str  # talking head, punch-in, screen recording, b-roll, text card...
    visual: str
    on_screen_text: str = ""
    broll_terms: list[str] = Field(default_factory=list)
    sfx: str = ""


class Claim(BaseModel):
    claim: str
    source_url: str = ""


class Writeup(BaseModel):
    script: list[ScriptBeat]
    storyboard: list[Shot]
    caption: str
    hashtags: list[str]
    carousel: list[str]
    claims_to_verify: list[Claim] = Field(default_factory=list)


class Draft(BaseModel):
    idea_id: str
    angle: str
    hooks: list[Hook]  # best first
    writeup: Writeup

    @property
    def best_hook(self) -> Hook:
        return self.hooks[0]

    def script_text(self) -> str:
        return "\n".join(b.line for b in self.writeup.script)

    def word_count(self) -> int:
        return len(self.script_text().split())


class RunReport(BaseModel):
    run_date: str
    started_at: datetime = Field(default_factory=utcnow)
    offline: bool = False
    dry_run: bool = False
    signals: dict[str, int] = Field(default_factory=dict)
    providers_used: dict[str, str] = Field(default_factory=dict)
    degraded: dict[str, str] = Field(default_factory=dict)
    clusters: int = 0
    llm_calls: int = 0
    notes: list[str] = Field(default_factory=list)
