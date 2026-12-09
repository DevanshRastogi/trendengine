"""Fallback chains: try each provider for a source in order until one returns signals."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from ..core.models import RawSignal

Provider = Callable[[], list[RawSignal]]


@dataclass
class ChainResult:
    source: str
    signals: list[RawSignal] = field(default_factory=list)
    provider: str = ""
    errors: dict[str, str] = field(default_factory=dict)

    @property
    def degraded(self) -> bool:
        return bool(self.errors)


@dataclass
class FallbackChain:
    source: str
    providers: list[tuple[str, Provider]]

    def run(self) -> ChainResult:
        result = ChainResult(source=self.source)
        for name, provider in self.providers:
            try:
                signals = provider()
            except Exception as e:  # one failing provider must never sink the run
                result.errors[name] = f"{type(e).__name__}: {e}"[:300]
                continue
            if signals:
                for s in signals:
                    s.provider = s.provider or name
                result.signals, result.provider = signals, name
                return result
            result.errors[name] = "returned no items"
        return result


class SkipProvider(Exception):
    """Raised when a provider is not configured (missing key); recorded, then the chain moves on."""
