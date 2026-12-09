from __future__ import annotations

from importlib import resources
from string import Template


def render(name: str, **values: object) -> str:
    text = resources.files("trendengine.prompts").joinpath(f"{name}.md").read_text(encoding="utf-8")
    return Template(text).safe_substitute({k: str(v) for k, v in values.items()})
