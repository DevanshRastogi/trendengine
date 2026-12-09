"""Markdown run report + per-idea storyboard files (shot-list format usable by the video-edit skills)."""

from __future__ import annotations

import re
from pathlib import Path

from ..core.models import Draft, RunReport, ScoredIdea


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "idea"


def storyboard_md(idea: ScoredIdea, draft: Draft) -> str:
    w = draft.writeup
    total = sum(s.duration for s in w.storyboard)
    lines = [
        f"# {idea.label}",
        "",
        f"- Format: vertical 9:16 reel, ~{total:.0f}s, {len(w.storyboard)} shots",
        f"- Angle: {draft.angle}",
        f"- Hook: \"{draft.best_hook.text}\" (on screen: {draft.best_hook.on_screen_text})",
        "",
        "## Script",
        "",
    ]
    for b in w.script:
        src = f" ([source]({b.source_url}))" if b.source_url else ""
        lines.append(f"**{b.beat.upper()}**: {b.line}{src}  ")
    lines += ["", "## Shot list", "", "| # | t (s) | dur | shot | visual | on-screen text | b-roll | sfx |",
              "|---|---|---|---|---|---|---|---|"]
    for i, s in enumerate(w.storyboard, 1):
        cells = [str(i), f"{s.t:.1f}", f"{s.duration:.1f}", s.shot_type, s.visual, s.on_screen_text,
                 ", ".join(s.broll_terms), s.sfx]
        lines.append("| " + " | ".join(c.replace("|", "/") for c in cells) + " |")
    if w.claims_to_verify:
        lines += ["", "## Claims to verify before recording", ""]
        lines += [f"- [ ] {c.claim}" + (f" ({c.source_url})" if c.source_url else "") for c in w.claims_to_verify]
    return "\n".join(lines) + "\n"


def idea_md(rank: int, idea: ScoredIdea, draft: Draft | None) -> str:
    s = idea.score
    out = [f"## {rank}. {idea.label}  ({s.total:.0f}/100)", "",
           f"*Why it scored:* {s.why}", "",
           f"velocity {s.velocity:.2f} · emotion {s.emotion:.2f} · niche {s.niche_fit:.2f} · "
           f"format {s.format_fit:.2f} · novelty {s.novelty:.2f} · {s.convergence} platform(s) · {s.lifecycle}", "",
           "Sources: " + " · ".join(f"[{i + 1}]({u})" for i, u in enumerate(idea.source_urls())), ""]
    if draft is None:
        out += ["_Draft not generated (LLM unavailable or budget reached). It will be retried next run._", ""]
        return "\n".join(out)
    out += ["**Hooks (judge-ranked)**", ""]
    out += [f"{i + 1}. {h.text}  _[{h.archetype}, {h.judge_score if h.judge_score is not None else '-'}]_"
            for i, h in enumerate(draft.hooks[:3])]
    out += ["", "**Script**", ""] + [f"> **{b.beat}**: {b.line}" for b in draft.writeup.script]
    out += ["", f"**Caption**", "", draft.writeup.caption, "",
            " ".join(f"#{h}" for h in draft.writeup.hashtags), ""]
    return "\n".join(out)


def write_digest(reports_dir: Path, report: RunReport, ideas: list[ScoredIdea], drafts: dict[str, Draft],
                 also_rans: list[ScoredIdea]) -> Path:
    reports_dir.mkdir(parents=True, exist_ok=True)
    sb_dir = reports_dir / "storyboards"
    sb_dir.mkdir(exist_ok=True)
    head = [f"# Content shortlist, {report.run_date}", ""]
    mode = ", ".join(m for m, on in (("offline", report.offline), ("dry run", report.dry_run)) if on)
    if mode:
        head += [f"_Mode: {mode}_", ""]
    head.append("Signals: " + ", ".join(f"{k} {v} (via {report.providers_used.get(k, '?')})"
                                        for k, v in report.signals.items()))
    head.append(f"Clusters: {report.clusters} · LLM calls: {report.llm_calls}")
    if report.degraded:
        head += ["", "**Degraded sources** (run continued on fallbacks):"]
        head += [f"- {k}: {v}" for k, v in report.degraded.items()]
    if report.notes:
        head += ["", "Notes:"] + [f"- {n}" for n in report.notes]
    head.append("")
    body = []
    for i, idea in enumerate(ideas, 1):
        draft = drafts.get(idea.idea_id)
        body.append(idea_md(i, idea, draft))
        if draft:
            (sb_dir / f"{report.run_date}{'-offline' if report.offline else ''}-{slug(idea.label)}.md").write_text(storyboard_md(idea, draft),
                                                                             encoding="utf-8")
    if also_rans:
        body += ["## Also rising", ""]
        body += [f"- {a.label} ({a.score.total:.0f}) - {a.score.why}" for a in also_rans]
    path = reports_dir / f"{report.run_date}{'-offline' if report.offline else ''}.md"
    path.write_text("\n".join(head + body) + "\n", encoding="utf-8")
    return path
