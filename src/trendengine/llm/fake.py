"""Deterministic stand-in LLM for --offline runs and tests. Produces valid, plausible JSON per task."""

from __future__ import annotations

from ..pipeline.score import heuristic_rating

ARCHETYPES = ["curiosity_gap", "stat_shock", "you_are_doing_it_wrong", "pov", "warning", "list", "myth_bust",
              "personal_story"]


def fake_llm(task: str, ctx: dict) -> dict:
    if task == "rate_clusters":
        return {"ratings": [heuristic_rating(c["index"], c["titles"]).model_dump() for c in ctx["clusters"]]}

    label = ctx.get("label", "this trend")
    short = " ".join(label.split()[:4])
    if task == "ideate":
        templates = [
            f"Nobody is telling you the real story behind {short}",
            f"This week {short} hit thousands of people at once",
            f"You're preparing for {short} completely wrong",
            f"POV: your manager just read about {short}",
            f"Before {short} reaches your job, do this",
            f"Three moves to make before {short} spreads",
            f"The biggest myth about {short}",
            f"I watched {short} happen to my friend",
        ]
        return {
            "angles": [f"Contrarian: {label} is overhyped", f"Do this now: protect yourself from {label}",
                       f"Stakes: what {label} means for your next 12 months"],
            "chosen_angle": f"Do this now: protect yourself from {label}",
            "hooks": [{"text": t, "archetype": a, "on_screen_text": " ".join(t.split()[:4]).upper()}
                      for t, a in zip(templates, ARCHETYPES)],
        }
    if task == "judge_hooks":
        hooks = ctx.get("hooks", [])
        return {"verdicts": [{"index": i, "score": round(9 - 0.4 * i, 1), "note": "fake judge"}
                             for i in range(len(hooks))]}
    if task == "write":
        urls = ctx.get("urls") or [""]
        hook = ctx.get("hook", f"Here's what {label} means for you")
        beats = [
            ("hook", hook, ""),
            ("context", f"This blew up across platforms this week: {label}.", urls[0]),
            ("point", "First, look at which tasks in your role are repetitive and written down.", ""),
            ("point", "Second, learn the tool before your manager asks you to.", ""),
            ("point", "Third, document the judgment calls only you can make.", ""),
            ("payoff", "People who own the tool get promoted. People who ignore it get audited.", ""),
            ("cta", "Save this, and tell me: is your team already using it?", ""),
        ]
        shots, t = [], 0.0
        for i, (beat, line, _) in enumerate(beats):
            for part in range(2):
                d = 1.8 if part == 0 else 2.2
                shots.append({"t": t, "duration": d,
                              "shot_type": ["punch_in", "talking_head", "broll", "text_card"][(i + part) % 4],
                              "visual": f"{beat} beat, part {part + 1}", "on_screen_text": " ".join(line.split()[:3]),
                              "broll_terms": ["office laptop", "ai interface"], "sfx": "whoosh" if part == 0 else ""})
                t += d
        return {
            "script": [{"beat": b, "line": line, "source_url": u} for b, line, u in beats],
            "storyboard": shots,
            "caption": f"{hook}\n\nWhat {label} means for you, in 40 seconds.\n\nIs your team already using it?",
            "hashtags": ["ai", "careers", "futureofwork", "jobsearch", "aitools"],
            "carousel": [hook, f"What happened: {label}", "Move 1: map repetitive tasks", "Move 2: learn the tool",
                         "Move 3: document your judgment", "Save this for your next 1:1"],
            "claims_to_verify": [{"claim": f"{label} is trending this week", "source_url": urls[0]}],
        }
    raise ValueError(f"fake LLM has no handler for task {task!r}")
