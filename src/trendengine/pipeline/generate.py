"""Draft generation per shortlisted idea: angles + hooks -> judge -> script, storyboard, caption, carousel."""

from __future__ import annotations

from ..core.config import Settings
from ..core.models import Draft, Hook, Ideation, JudgeResult, ScoredIdea, Writeup
from ..llm.router import LLMRouter
from ..prompts import render


def system_prompt(settings: Settings) -> str:
    p = settings.persona
    return render("system", account=p.account, audience=" ".join(p.audience.split()), voice=p.voice,
                  avoid=", ".join(p.avoid) or "nothing")


def _evidence(idea: ScoredIdea) -> str:
    lines = []
    for s in sorted(idea.cluster.signals, key=lambda s: -s.velocity())[:8]:
        m = ", ".join(f"{k} {int(v):,}" for k, v in s.metrics.items() if v and k != "upvote_ratio")
        lines.append(f"- [{s.source.value}/{s.community}] {s.title} ({m}) {s.url}")
    return "\n".join(lines)


def _sources(idea: ScoredIdea) -> str:
    lines = []
    for s in sorted(idea.cluster.signals, key=lambda s: -s.velocity())[:8]:
        extra = f" - {s.text[:300]}" if s.text else ""
        lines.append(f"- {s.title}{extra}\n  url: {s.url}")
    return "\n".join(lines)


def generate_draft(idea: ScoredIdea, router: LLMRouter, settings: Settings) -> Draft:
    system = system_prompt(settings)
    ctx = {"label": idea.label, "urls": idea.source_urls(), "titles": [s.title for s in idea.cluster.signals]}

    ideation = router.json("ideate", system, render("ideate", label=idea.label, evidence=_evidence(idea)),
                           Ideation, context=ctx)
    hooks = [h for h in ideation.hooks if h.text.strip()][:8]
    if not hooks:
        raise ValueError("no hooks generated")

    listing = "\n".join(f"{i}. {h.text}  [on screen: {h.on_screen_text}]" for i, h in enumerate(hooks))
    judged = router.json("judge_hooks", system,
                         render("judge_hooks", label=idea.label, angle=ideation.chosen_angle, hooks=listing),
                         JudgeResult, context={**ctx, "hooks": [h.text for h in hooks]}, temperature=0.1)
    for v in judged.verdicts:
        if 0 <= v.index < len(hooks):
            hooks[v.index].judge_score = v.score
    ranked: list[Hook] = sorted(hooks, key=lambda h: -(h.judge_score or 0))

    writeup = router.json("write", system,
                          render("write", label=idea.label, angle=ideation.chosen_angle, hook=ranked[0].text,
                                 sources=_sources(idea)),
                          Writeup, context={**ctx, "hook": ranked[0].text, "angle": ideation.chosen_angle})
    writeup = _guard(writeup, set(idea.source_urls(limit=50)))
    return Draft(idea_id=idea.idea_id, angle=ideation.chosen_angle, hooks=ranked, writeup=writeup)


def _guard(w: Writeup, allowed: set[str]) -> Writeup:
    """Hallucination guard: a cited URL must be one we actually collected; otherwise flag it."""
    for beat in w.script:
        if beat.source_url and beat.source_url not in allowed:
            beat.source_url = ""
    for c in w.claims_to_verify:
        if c.source_url and c.source_url not in allowed:
            c.claim = f"[UNSOURCED - verify manually] {c.claim}"
            c.source_url = ""
    # re-time the storyboard so shots are contiguous even if the model's arithmetic drifted
    t = 0.0
    for shot in w.storyboard:
        shot.t = round(t, 2)
        t += max(shot.duration, 0.5)
    w.hashtags = [h.lstrip("#").replace(" ", "") for h in w.hashtags if h.strip()][:10]
    return w
