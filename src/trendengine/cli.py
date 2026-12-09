"""Command line: trendengine doctor | run-daily | collect | shortlist | publish-due | feedback | notion-init ..."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

import typer

from .core.config import SECRET_KEYS, load_settings, secret
from .core.models import RunReport
from .engine import Engine

app = typer.Typer(add_completion=False, no_args_is_help=True,
                  help="Trend monitoring -> virality scoring -> content drafts -> Instagram queue.")

OFFLINE = typer.Option(False, "--offline", help="Use bundled sample signals and a fake LLM. No network.")
DRY = typer.Option(False, "--dry-run", help="Write nothing to Notion or Instagram.")


def _engine(offline: bool = False, dry_run: bool = False) -> Engine:
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    return Engine(load_settings(), offline=offline, dry_run=dry_run)


@app.command()
def doctor() -> None:
    """Check every key and API connection."""
    eng = _engine()
    from .llm.providers import Gemini, Groq
    from .sources.reddit import RedditOAuth
    from .sources.youtube import YouTubeAPI

    checks = {
        "YouTube Data API": lambda: YouTubeAPI(eng.http, eng.settings).ping(),
        "Reddit OAuth": lambda: RedditOAuth(eng.http, eng.settings).ping(),
        "Google Trends RSS": lambda: f"ok ({eng.http.request('GET', 'https://trends.google.com/trending/rss', params={'geo': eng.settings.sources.trends.geos[0]}).status_code})",
        "Gemini": lambda: Gemini(eng.http, eng.settings).ping(),
        "Groq": lambda: Groq(eng.http, eng.settings).ping(),
        "Apify": lambda: f"ok ({eng.apify.me().get('data', {}).get('username', '?')})",
        "Notion": eng.notion.ping,
        "Notion database": lambda: (eng.notion.db_id and "ok"),
        "Instagram": eng.instagram.ping,
    }
    eng.http.retries = 0
    bad = 0
    for name, fn in checks.items():
        try:
            typer.echo(f"  [ok]   {name}: {fn()}")
        except Exception as e:  # report and keep going
            bad += 1
            typer.echo(f"  [FAIL] {name}: {str(e)[:160]}")
    missing = [k for k in SECRET_KEYS if not secret(k)]
    if missing:
        typer.echo("\nUnset: " + ", ".join(missing))
    typer.echo(f"\nState DB: {eng.settings.db_path()}")
    typer.echo(f"LLM calls used today: {eng.store.llm_calls_today(__import__('datetime').date.today().isoformat())}"
               f" / {eng.settings.llm.max_calls_per_day}")
    typer.echo("All checks passed." if not bad else f"{bad} check(s) failed; fallbacks will cover what they can.")


@app.command("run-daily")
def run_daily(offline: bool = OFFLINE, dry_run: bool = DRY,
              fresh: bool = typer.Option(False, "--fresh", help="Re-pull sources even if collected today.")) -> None:
    """Full daily pipeline: collect, score, draft, sync to Notion, write the digest."""
    eng = _engine(offline, dry_run)
    try:
        path, report, ideas, drafts = eng.run_daily(fresh=fresh)
    finally:
        eng.close()
    typer.echo(f"Signals: {report.signals}  via {report.providers_used}")
    if report.degraded:
        typer.echo(f"Degraded: {list(report.degraded)}")
    for i, idea in enumerate(ideas, 1):
        hook = drafts[idea.idea_id].best_hook.text if idea.idea_id in drafts else "(no draft)"
        typer.echo(f"{i}. [{idea.score.total:5.1f}] {idea.label}\n     hook: {hook}")
    for n in report.notes:
        typer.echo(f"note: {n}")
    typer.echo(f"\nDigest: {path}")


@app.command()
def collect(offline: bool = OFFLINE, fresh: bool = typer.Option(False, "--fresh")) -> None:
    """Only pull signals from the sources (cached for the day)."""
    eng = _engine(offline, True)
    report = RunReport(run_date=eng.run_date(), offline=offline)
    signals = eng.collect(report, fresh=fresh)
    typer.echo(f"{len(signals)} signals: {report.signals} via {report.providers_used}")
    for src, err in report.degraded.items():
        typer.echo(f"degraded {src}: {err}")
    eng.close()


@app.command()
def shortlist(offline: bool = OFFLINE) -> None:
    """Collect (or reuse today's) signals and print the scored shortlist without drafting."""
    eng = _engine(offline, True)
    report = RunReport(run_date=eng.run_date(), offline=offline)
    signals = eng.collect(report)
    ideas, also = eng.shortlist(signals, report)
    typer.echo(f"{len(signals)} signals {report.signals} -> {report.clusters} clusters -> {len(ideas)} ideas")
    for src, err in report.degraded.items():
        typer.echo(f"degraded {src}: {err[:200]}")
    for n in report.notes:
        typer.echo(f"note: {n[:200]}")
    if not ideas:
        typer.echo("No cluster passed the niche filter (min_niche_fit). Add keys for more sources, or lower it.")
    for i, idea in enumerate(ideas, 1):
        typer.echo(f"{i}. [{idea.score.total:5.1f}] {idea.label}\n     {idea.score.why}")
    for a in also:
        typer.echo(f"   also: [{a.score.total:5.1f}] {a.label}")
    eng.close()


@app.command("publish-due")
def publish_due(dry_run: bool = DRY) -> None:
    """Approved -> Scheduled (assigns slots), then publish everything due to Instagram."""
    if not _notion_ready("publish-due"):
        return
    eng = _engine(False, dry_run)
    for line in eng.publish_due() or ["nothing due"]:
        typer.echo(line)
    eng.close()


def _notion_ready(command: str) -> bool:
    """Scheduled jobs must not fail (and email you) before Notion is set up: skip with exit code 0."""
    missing = [k for k in ("NOTION_TOKEN", "NOTION_DATABASE_ID") if not secret(k)]
    if missing:
        typer.echo(f"{command}: skipped, not configured yet ({', '.join(missing)} unset)")
        return False
    return True


@app.command()
def feedback(dry_run: bool = DRY) -> None:
    """Pull Instagram insights for posted ideas and re-fit the scoring weights."""
    if not _notion_ready("feedback"):
        return
    eng = _engine(False, dry_run)
    path, text = eng.feedback()
    typer.echo(text)
    typer.echo(f"Report: {path}")
    eng.close()


@app.command("notion-init")
def notion_init(parent: Optional[str] = typer.Option(None, help="Parent page id (default NOTION_PARENT_PAGE_ID)")) -> None:
    """Create the 'Content Ideas' database under a page shared with your integration."""
    eng = _engine()
    parent = parent or secret("NOTION_PARENT_PAGE_ID")
    if not parent:
        raise typer.BadParameter("pass --parent or set NOTION_PARENT_PAGE_ID")
    db_id = eng.notion.create_database(parent.replace("-", "")[-32:])
    typer.echo(f"Created database. Add this to .env and GitHub secrets:\nNOTION_DATABASE_ID={db_id}")


@app.command("refresh-ig-token")
def refresh_ig_token(out: Path = typer.Option(..., help="File to write the new token to (never printed).")) -> None:
    """Refresh the 60-day Instagram token; the workflow stores it back as a GitHub secret."""
    eng = _engine()
    out.write_text(eng.instagram.refresh_token(), encoding="utf-8")
    typer.echo(f"New token written to {out}")


if __name__ == "__main__":
    app()
