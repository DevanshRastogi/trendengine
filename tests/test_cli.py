from __future__ import annotations

from typer.testing import CliRunner

from trendengine.cli import app


def test_scheduled_commands_skip_cleanly_without_notion(settings, monkeypatch):
    monkeypatch.setenv("NOTION_TOKEN", "")
    monkeypatch.setenv("NOTION_DATABASE_ID", "")
    runner = CliRunner()
    for cmd in ("publish-due", "feedback"):
        result = runner.invoke(app, [cmd])
        assert result.exit_code == 0, result.output
        assert "skipped, not configured yet" in result.output
