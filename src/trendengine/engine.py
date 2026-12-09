"""Orchestrates the stages: collect -> cluster -> score -> generate -> Notion/digest; publish; feedback."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from .core.config import Settings, secret
from .core.http import Http, HttpError
from .core.models import Draft, RawSignal, RunReport, ScoredIdea, TopicCluster, utcnow
from .core.store import Store
from .feedback.reweight import report_md, suggest_weights
from .llm.fake import fake_llm
from .llm.providers import Gemini, build_providers
from .llm.router import Embedder, LLMRouter, LLMUnavailable
from .pipeline.cluster import cluster_signals, normalize
from .pipeline.generate import generate_draft, system_prompt
from .pipeline.score import compose, lifecycle, novelty, rate_clusters, signal_strengths
from .publish.instagram import Instagram, InstagramNotConfigured, PublishError
from .sinks.digest import write_digest
from .sinks.notion import Notion, NotionNotConfigured
from .sources.apify import Apify
from .sources.base import SkipProvider
from .sources.collect import collect
from .sources.trends import interest_slopes


class Engine:
    def __init__(self, settings: Settings, offline: bool = False, dry_run: bool = False,
                 transport: httpx.BaseTransport | None = None, store: Store | None = None):
        self.settings = settings
        self.offline = offline
        self.dry_run = dry_run
        self.http = Http(transport=transport)
        # offline runs never touch the real state, so fixtures can't pollute the baselines
        self.store = store or Store(":memory:" if offline else settings.db_path())
        self.apify = Apify(self.http, settings.apify.timeout_seconds)
        self.router = LLMRouter(settings, self.store, [] if offline else build_providers(self.http, settings),
                                fake=fake_llm if offline else None)
        gemini = Gemini(self.http, settings) if (not offline and secret("GEMINI_API_KEY")) else None
        self.embedder = Embedder(self.store, gemini)
        self.notion = Notion(self.http, settings)
        self.instagram = Instagram(self.http, settings)

    def run_date(self) -> str:
        return datetime.now(ZoneInfo(self.settings.timezone)).date().isoformat()

    # ---- stage 1: collect ----------------------------------------------------------------
    def collect(self, report: RunReport, fresh: bool = False) -> list[RawSignal]:
        key = f"collect:{report.run_date}"
        cached = None if (fresh or self.offline) else self.store.cache_get(key)
        if cached:
            report.notes.append("signals reused from today's earlier collection (use --fresh to re-pull)")
            signals = [RawSignal.model_validate(s) for s in cached["signals"]]
            report.signals, report.providers_used, report.degraded = (cached["counts"], cached["providers"],
                                                                      cached["degraded"])
            return signals
        signals = collect(self.settings, self.http, self.apify, report, offline=self.offline)
        if not self.offline and not report.degraded:  # never pin a degraded pull for the whole day
            self.store.cache_set(key, {"signals": [s.model_dump(mode="json") for s in signals],
                                       "counts": report.signals, "providers": report.providers_used,
                                       "degraded": report.degraded})
        return signals

    # ---- stage 2: cluster + score -------------------------------------------------------------
    def shortlist(self, signals: list[RawSignal], report: RunReport) -> tuple[list[ScoredIdea], list[ScoredIdea]]:
        cfg, sc = self.settings.pipeline, self.settings.scoring
        if not signals:
            return [], []
        strength = signal_strengths(signals, self.store, report.run_date, self.settings)
        if len(signals) > cfg.max_signals:
            # keep the strongest per source in proportion, so a flood of YouTube results can't crowd out Reddit/Trends
            by_src: dict = {}
            for s in sorted(signals, key=lambda s: -strength[s.key]):
                by_src.setdefault(s.source, []).append(s)
            share = {src: max(10, round(cfg.max_signals * len(v) / len(signals))) for src, v in by_src.items()}
            signals = [s for src, v in by_src.items() for s in v[: share[src]]]
            report.notes.append(f"clustered the strongest {len(signals)} signals")
        embeddings =self.embedder.embed([s.title for s in signals])
        if embeddings is None and self.embedder.error:
            report.notes.append(f"embeddings unavailable, clustered with fuzzy matching: {self.embedder.error}")
        clusters = cluster_signals(signals, strength, embeddings, cfg.cluster_similarity, cfg.fuzzy_similarity)
        report.clusters = len(clusters)

        def cluster_velocity(c: TopicCluster) -> float:
            return min(1.0, max(strength[s.key] for s in c.signals) + 0.05 * (len(c.signals) - 1))

        def conv(c: TopicCluster) -> float:
            return sc.convergence_multiplier.get(min(len(c.sources), max(sc.convergence_multiplier)), 1.0)

        pre = sorted(clusters, key=lambda c: -cluster_velocity(c) * conv(c))[: cfg.rate_top_clusters]
        ratings = rate_clusters(pre, self.router, system_prompt(self.settings), report.notes)

        kept = [(i, c) for i, c in enumerate(pre)
                if not ratings[i].reject and ratings[i].niche_fit >= cfg.min_niche_fit]
        for i, c in kept:
            c.label = ratings[i].label or c.label

        # optional enrichment: 7-day Google Trends slope for the strongest clusters (Apify, free credit)
        if not self.offline and secret("APIFY_TOKEN") and self.settings.sources.trends.enabled:
            top = kept[: self.settings.sources.trends.enrich_top_clusters]
            terms = {(ratings[i].search_term or normalize(c.label)): c for i, c in top}
            try:
                for term, slope in interest_slopes(self.apify, self.settings, list(terms)).items():
                    if term in terms:
                        terms[term].trend_slope = slope
            except (SkipProvider, HttpError, ValueError) as e:
                report.notes.append(f"trend-slope enrichment skipped: {e}")

        weights = self.settings.normalized_weights(self.store.kv_get("weights_override"))
        recent_rows = self.store.recent_ideas(cfg.novelty_lookback_days, report.run_date)
        label_vecs = self.embedder.embed([c.label for _, c in kept]) if kept else None
        recent = [(r["label"], None) for r in recent_rows]
        if label_vecs is not None:
            import json
            recent = [(r["label"], json.loads(r["embedding"]) if r["embedding"] else None) for r in recent_rows]

        ideas = []
        for n, (i, c) in enumerate(kept):
            vec = label_vecs[n] if label_vecs else None
            nov = novelty(c.label, vec, recent)
            if nov < 0.15:
                report.notes.append(f"skipped near-duplicate of a recent idea: {c.label}")
                continue
            score = compose(cluster_velocity(c), ratings[i], len(c.sources),
                            lifecycle(c, sc.early_hours), nov, self.settings, weights)
            idea_id = TopicCluster.make_id(normalize(c.label))
            idea = ScoredIdea(idea_id=idea_id, label=c.label, cluster=c, score=score,
                              rating_reason=ratings[i].reason)
            ideas.append((idea, vec))
        ideas.sort(key=lambda t: -t[0].score.total)
        top = ideas[: cfg.shortlist_size]
        for idea, vec in top:
            self.store.save_idea(idea.idea_id, report.run_date, idea.label, idea.score.model_dump(), None, vec)
        return [t[0] for t in top], [t[0] for t in ideas[cfg.shortlist_size: cfg.shortlist_size + 10]]

    # ---- stage 3: drafts --------------------------------------------------------------------
    def generate(self, ideas: list[ScoredIdea], report: RunReport) -> dict[str, Draft]:
        drafts: dict[str, Draft] = {}
        for idea in ideas:
            row = self.store.get_idea(idea.idea_id)
            if row is not None and row["draft_json"]:
                drafts[idea.idea_id] = Draft.model_validate_json(row["draft_json"])
                continue
            try:
                draft = generate_draft(idea, self.router, self.settings)
            except (LLMUnavailable, ValueError) as e:
                report.notes.append(f"draft for '{idea.label}' not generated: {str(e)[:200]}")
                continue
            drafts[idea.idea_id] = draft
            self.store.save_idea(idea.idea_id, report.run_date, idea.label, idea.score.model_dump(),
                                 draft.model_dump(mode="json"))
        return drafts

    # ---- daily run ----------------------------------------------------------------------------
    def run_daily(self, fresh: bool = False) -> tuple[Path, RunReport, list[ScoredIdea], dict[str, Draft]]:
        report = RunReport(run_date=self.run_date(), offline=self.offline, dry_run=self.dry_run)
        signals = self.collect(report, fresh=fresh)
        if not self.offline:
            self.store.save_signals(report.run_date, signals)
            self.store.prune()
        ideas, also = self.shortlist(signals, report)
        drafts = self.generate(ideas, report)
        report.llm_calls = self.router.calls
        if self.router.errors:
            report.notes += [f"LLM: {e}" for e in self.router.errors[-3:]]

        if not (self.dry_run or self.offline):
            try:
                for idea in ideas:
                    page_id = self.notion.upsert_idea(idea, drafts.get(idea.idea_id), report.run_date)
                    self.store.set_idea_page(idea.idea_id, page_id)
                report.notes.append(f"{len(ideas)} ideas synced to Notion")
            except NotionNotConfigured as e:
                report.notes.append(f"Notion skipped: {e}")
            except HttpError as e:
                report.degraded["notion"] = str(e)
        path = write_digest(self.settings.reports_dir(), report, ideas, drafts, also)
        return path, report, ideas, drafts

    # ---- publishing ------------------------------------------------------------------------------
    def publish_due(self) -> list[str]:
        log: list[str] = []
        if self.dry_run:
            log.append("dry run: Approved items would be given a slot and moved to Scheduled")
        else:
            moved = self.notion.schedule_approved()
            log += [f"scheduled {pid}" for pid in moved]
        for post in self.notion.due_posts():
            if not post.media_urls:
                msg = "Due, but waiting for a file in Final media"
                log.append(f"{post.topic}: {msg}")
                if not self.dry_run:
                    self.notion.note(post.page_id, msg)
                continue
            if self.dry_run:
                log.append(f"would publish {post.format} '{post.topic}' ({len(post.media_urls)} file(s))")
                continue
            try:
                media_id, link = self.instagram.publish(post.format, post.media_urls, post.caption)
            except (PublishError, HttpError, InstagramNotConfigured) as e:
                self.notion.note(post.page_id, f"Publish failed: {e}", status="Failed")
                log.append(f"FAILED {post.topic}: {e}")
                continue
            self.notion.mark_posted(post.page_id, media_id, link)
            log.append(f"published {post.topic} -> {link or media_id}")
        return log

    # ---- feedback ------------------------------------------------------------------------------------
    def feedback(self) -> tuple[Path, str]:
        fb = self.settings.feedback
        for page_id, idea_id, media_id in self.notion.posted():
            try:
                metrics = self.instagram.insights(media_id)
            except (HttpError, InstagramNotConfigured):
                continue
            if not metrics:
                continue
            if not self.dry_run:
                self.notion.set_metrics(page_id, metrics)
            self.store.save_metrics(idea_id, media_id, metrics)
        rows = self.store.metrics_with_scores()
        current = self.settings.normalized_weights(self.store.kv_get("weights_override"))
        corr, suggested = suggest_weights(rows, current, fb.learning_rate) if rows else ({}, current)
        applied = bool(rows) and len(rows) >= fb.min_posts and fb.auto_apply and not self.dry_run
        if applied:
            self.store.kv_set("weights_override", suggested)
        text = report_md(len(rows), corr, current, suggested, applied, fb.min_posts)
        out = self.settings.reports_dir() / f"feedback-{self.run_date()}.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        return out, text

    def close(self) -> None:
        self.store.close()


__all__ = ["Engine", "utcnow"]
