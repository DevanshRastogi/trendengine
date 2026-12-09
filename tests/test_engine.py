from __future__ import annotations

from trendengine.engine import Engine


def test_offline_daily_run_end_to_end(settings):
    eng = Engine(settings, offline=True, dry_run=True)
    path, report, ideas, drafts = eng.run_daily()
    eng.close()
    assert len(ideas) == settings.pipeline.shortlist_size
    assert len(drafts) == len(ideas)
    assert ideas == sorted(ideas, key=lambda i: -i.score.total)
    # the off-niche trends in the fixtures (sports, celebrity, gadget) never make the list
    labels = " ".join(i.label.lower() for i in ideas)
    assert "championship" not in labels and "celebrity" not in labels and "gaming phone" not in labels
    # the story seen on 3 platforms wins
    assert ideas[0].score.convergence == 3
    text = path.read_text(encoding="utf-8")
    assert "Content shortlist" in text and "Hooks (judge-ranked)" in text
    storyboards = list((path.parent / "storyboards").glob("*.md"))
    assert len(storyboards) == len(ideas)


def test_drafts_are_reused_not_regenerated(settings, store):
    eng = Engine(settings, offline=True, dry_run=True, store=store)
    _, _, ideas, drafts = eng.run_daily()
    calls = []
    eng.router.fake = lambda task, ctx: calls.append(task) or {}
    report_ideas = eng.generate(ideas, type("R", (), {"notes": []})())
    assert calls == [] and set(report_ideas) == set(drafts)
