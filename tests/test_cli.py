from __future__ import annotations

from typer.testing import CliRunner

from trendengine.cli import app
from trendengine.setup_wizard import parse_notion_id, read_env


def test_scheduled_commands_skip_cleanly_without_notion(settings, monkeypatch):
    monkeypatch.setenv("NOTION_TOKEN", "")
    monkeypatch.setenv("NOTION_DATABASE_ID", "")
    runner = CliRunner()
    for cmd in ("publish-due", "feedback"):
        result = runner.invoke(app, [cmd])
        assert result.exit_code == 0, result.output
        assert "skipped, not configured yet" in result.output


def test_parse_notion_id_from_link_or_id():
    pid = "431b371be600802aa47feb46c54f9747"
    assert parse_notion_id(f"https://app.notion.com/p/TrendEngine-{pid}") == pid
    assert parse_notion_id("431b371b-e600-802a-a47f-eb46c54f9747") == pid
    assert parse_notion_id("not a page") is None


def test_init_wizard_writes_env(tmp_path):
    env = tmp_path / ".env"
    env.write_text("GROQ_API_KEY=existing\n", encoding="utf-8")
    answers = [
        "gem-key",                                     # GEMINI_API_KEY
        "",                                            # GROQ_API_KEY: keep existing
        "yt-key",                                      # YOUTUBE_API_KEY
        "ntn_x",                                       # NOTION_TOKEN
        "nope",                                        # NOTION_PARENT_PAGE_ID: rejected, asked again
        "https://notion.so/p/Page-431b371be600802aa47feb46c54f9747",
        "", "", "", "",                                # optional keys skipped
    ]
    result = CliRunner().invoke(app, ["init", "--env-file", str(env), "--skip-checks"],
                                input="\n".join(answers) + "\n")
    assert result.exit_code == 0, result.output
    assert "doesn't contain a Notion page id" in result.output
    values = read_env(env)
    assert values["GEMINI_API_KEY"] == "gem-key"
    assert values["GROQ_API_KEY"] == "existing"
    assert values["NOTION_PARENT_PAGE_ID"] == "431b371be600802aa47feb46c54f9747"
    assert values["APIFY_TOKEN"] == ""
    assert "gem-key" not in result.output  # keys are typed hidden, never echoed
