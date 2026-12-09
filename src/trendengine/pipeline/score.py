"""Virality scoring: velocity vs baselines, cross-platform convergence, lifecycle, LLM niche/emotion, novelty."""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from datetime import datetime

from ..core.config import Settings
from ..core.models import (ClusterRating, RatingBatch, RawSignal, ScoreBreakdown, ScoredIdea, SourceName,
                           TopicCluster, utcnow)
from ..core.store import Store
from ..llm.router import LLMRouter, LLMUnavailable
from ..prompts import render
from .cluster import cosine, fuzzy_sim, normalize

NICHE_WORDS = {
    "ai", "gpt", "chatgpt", "llm", "model", "agent", "openai", "claude", "gemini", "automation", "job", "jobs",
    "career", "resume", "interview", "hiring", "recruit", "salary", "pay", "layoff", "skill", "degree", "work",
    "manager", "company", "engineer", "analyst", "prompt", "intern", "promotion", "remote", "productivity",
}


def sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))


def signal_strengths(signals: list[RawSignal], store: Store, run_date: str, settings: Settings,
                     now: datetime | None = None) -> dict[str, float]:
    """Normalised 0-1 velocity per signal: z-score vs stored baseline (or today's batch while history is thin)."""
    now = now or utcnow()
    logv = {s.key: math.log1p(max(s.velocity(now), 0.0)) for s in signals}
    by_source: dict[SourceName, list[float]] = defaultdict(list)
    for s in signals:
        by_source[s.source].append(logv[s.key])
    batch = {src: (statistics.fmean(v), statistics.pstdev(v) or 1.0) if len(v) >= 3 else None
             for src, v in by_source.items()}
    out: dict[str, float] = {}
    for s in signals:
        stats = store.baseline_stats(s.source.value, s.community, run_date, settings.scoring.baseline_min_samples)
        stats = stats or batch.get(s.source)
        z = 0.0 if stats is None else (logv[s.key] - stats[0]) / stats[1]
        if s.source is SourceName.youtube:
            # outlier ratio: views far above channel size is the classic "this is spreading" tell
            subs = max(s.metrics.get("subscribers", 0), 1000)
            z += 0.5 * max(-1.0, min(2.0, math.log10(max(s.metrics.get("views", 0), 1) / subs)))
        out[s.key] = sigmoid(z)
    return out


def heuristic_rating(index: int, titles: list[str]) -> ClusterRating:
    """Keyword fallback used when no LLM is reachable (and by the offline fake LLM)."""
    words = set(normalize(" ".join(titles)).split()) | set(" ".join(titles).lower().split())
    hits = len(words & NICHE_WORDS)
    niche = min(10.0, 2.0 + 2.5 * hits)
    fear = 8.0 if words & {"replac", "replace", "layoff", "reject", "rejected", "lose"} else 4.0
    money = 7.0 if words & {"salary", "pay", "money"} else 3.0
    controversy = 7.0 if words & {"worth", "replac", "replace"} else 4.0
    label = titles[0] if titles else "untitled"
    return ClusterRating(
        index=index, label=" ".join(label.split()[:8]), search_term=" ".join(normalize(label).split()[:3]),
        niche_fit=niche, format_fit=7.0 if hits else 4.0,
        emotion={"fear": fear, "money": money, "status": 4.0, "curiosity": 6.0, "controversy": controversy},
        reject=hits == 0, reason=f"keyword heuristic ({hits} niche terms)",
    )


def _cluster_block(index: int, c: TopicCluster) -> str:
    lines = [f"Cluster {index} (platforms: {', '.join(sorted(s.value for s in c.sources))})"]
    for s in sorted(c.signals, key=lambda s: -s.velocity())[:5]:
        lines.append(f"  - [{s.source.value}/{s.community}] {s.title}")
    return "\n".join(lines)


def rate_clusters(clusters: list[TopicCluster], router: LLMRouter, system: str,
                  notes: list[str]) -> dict[int, ClusterRating]:
    ratings: dict[int, ClusterRating] = {}
    for start in range(0, len(clusters), 15):
        chunk = clusters[start:start + 15]
        prompt = render("rate_clusters", clusters="\n\n".join(_cluster_block(start + i, c) for i, c in enumerate(chunk)))
        ctx = {"clusters": [{"index": start + i, "titles": [s.title for s in c.signals]} for i, c in enumerate(chunk)]}
        try:
            batch = router.json("rate_clusters", system, prompt, RatingBatch, context=ctx, temperature=0.2)
            for r in batch.ratings:
                ratings[r.index] = r
        except LLMUnavailable as e:
            notes.append(f"LLM rating unavailable, used keyword heuristic: {e}")
        for i, c in enumerate(chunk):
            ratings.setdefault(start + i, heuristic_rating(start + i, [s.title for s in c.signals]))
    return ratings


def lifecycle(cluster: TopicCluster, early_hours: int, now: datetime | None = None) -> str:
    ages = [s.age_hours(now) for s in cluster.signals]
    youngest, oldest = min(ages), max(ages)
    if cluster.trend_slope is not None and cluster.trend_slope < -0.05:
        return "peaked"
    if youngest <= early_hours and oldest <= 2 * early_hours:
        return "early"
    if oldest > 3 * early_hours and (cluster.trend_slope is None or cluster.trend_slope <= 0):
        return "peaked"
    return "growing"


def novelty(label: str, vec: list[float] | None, recent: list[tuple[str, list[float] | None]]) -> float:
    best = 0.0
    for old_label, old_vec in recent:
        if vec is not None and old_vec is not None:
            sim = max(0.0, cosine(vec, old_vec))
        else:
            sim = fuzzy_sim(label, old_label)
        best = max(best, sim)
    return round(1 - best, 3)


def emotion_score(emotion: dict[str, float]) -> float:
    if not emotion:
        return 0.4
    vals = [max(0.0, min(10.0, v)) for v in emotion.values()]
    return (0.6 * max(vals) + 0.4 * statistics.fmean(vals)) / 10


def compose(velocity: float, rating: ClusterRating, convergence: int, stage: str, nov: float,
            settings: Settings, weights: dict[str, float]) -> ScoreBreakdown:
    sc = settings.scoring
    factors = {
        "velocity": velocity,
        "emotion": emotion_score(rating.emotion),
        "niche_fit": rating.niche_fit / 10,
        "format_fit": rating.format_fit / 10,
    }
    base = sum(weights.get(k, 0) * v for k, v in factors.items())
    conv_mult = sc.convergence_multiplier.get(min(convergence, max(sc.convergence_multiplier)), 1.0)
    max_conv = max(sc.convergence_multiplier.values())
    max_life = max(sc.lifecycle_multiplier.values())
    # every multiplier is divided by its maximum, so 100 means "best possible on every axis"
    total = (base * (conv_mult / max_conv) * (sc.lifecycle_multiplier.get(stage, 1.0) / max_life)
             * (0.5 + 0.5 * nov))
    top_emotion = max(rating.emotion.items(), key=lambda kv: kv[1]) if rating.emotion else ("curiosity", 0)
    why = (f"{convergence} platform{'s' if convergence > 1 else ''}, {stage}, velocity {velocity:.2f}, "
           f"niche {rating.niche_fit:.0f}/10, strongest emotion {top_emotion[0]} {top_emotion[1]:.0f}/10, "
           f"novelty {nov:.2f}. {rating.reason}").strip()
    return ScoreBreakdown(
        velocity=round(velocity, 3), emotion=round(factors["emotion"], 3), niche_fit=round(factors["niche_fit"], 3),
        format_fit=round(factors["format_fit"], 3), novelty=nov, convergence=convergence, lifecycle=stage,
        total=round(min(1.0, total) * 100, 1), why=why,
    )
