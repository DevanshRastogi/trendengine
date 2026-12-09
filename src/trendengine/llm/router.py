"""Routes JSON tasks across free providers with caching, a daily call budget, pacing and validation."""

from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import date
from typing import Any, Callable, TypeVar

from pydantic import BaseModel, ValidationError

from ..core.config import Settings
from ..core.store import Store
from .providers import LLMProvider, ProviderUnavailable

T = TypeVar("T", bound=BaseModel)


class LLMUnavailable(RuntimeError):
    pass


def extract_json(text: str) -> Any:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=-1)
        end = max(text.rfind("}"), text.rfind("]"))
        if start >= 0 and end > start:
            return json.loads(text[start:end + 1])
        raise


class LLMRouter:
    def __init__(self, settings: Settings, store: Store, providers: list[LLMProvider],
                 fake: Callable[[str, dict], dict] | None = None, sleep: Callable[[float], None] = time.sleep):
        self.cfg = settings.llm
        self.store = store
        self.providers = providers
        self.fake = fake
        self.sleep = sleep
        self._last_call = 0.0
        self.calls = 0
        self.errors: list[str] = []

    def json(self, task: str, system: str, prompt: str, model: type[T], context: dict | None = None,
             temperature: float | None = None) -> T:
        if self.fake is not None:
            return model.model_validate(self.fake(task, context or {}))

        key = "llm:" + hashlib.sha256(f"{task}\n{system}\n{prompt}".encode()).hexdigest()
        cached = self.store.cache_get(key)
        if cached is not None:
            try:
                return model.model_validate(cached)
            except ValidationError:
                pass

        first_error = len(self.errors)
        today = date.today().isoformat()
        temp =self.cfg.temperature if temperature is None else temperature
        for provider in self.providers:
            if self.store.llm_calls_today(today) >= self.cfg.max_calls_per_day:
                raise LLMUnavailable(f"daily LLM budget of {self.cfg.max_calls_per_day} calls used up")
            attempt_prompt = prompt
            for attempt in range(2):
                self._pace()
                try:
                    raw = provider.complete(system, attempt_prompt, temp)
                except ProviderUnavailable as e:
                    self.errors.append(f"{provider.name}: {e}")
                    break
                except Exception as e:
                    self.store.record_llm_call(today, provider.name)
                    self.errors.append(f"{provider.name}: {e}"[:300])
                    break
                self.store.record_llm_call(today, provider.name)
                self.calls += 1
                try:
                    data = extract_json(raw)
                    if isinstance(data, list) and len(model.model_fields) == 1:
                        data = {next(iter(model.model_fields)): data}
                    obj = model.model_validate(data)
                except (ValueError, ValidationError) as e:
                    self.errors.append(f"{provider.name} invalid JSON for {task}: {str(e)[:200]}")
                    attempt_prompt = (prompt + "\n\nYour previous answer was invalid: "
                                      f"{str(e)[:500]}\nReturn ONLY valid JSON in the exact shape requested.")
                    continue
                self.store.cache_set(key, obj.model_dump(mode="json"))
                return obj
        raise LLMUnavailable("; ".join(self.errors[first_error:][-4:]) or "no LLM provider configured")

    def _pace(self) -> None:
        wait = self.cfg.min_seconds_between_calls - (time.monotonic() - self._last_call)
        if wait > 0 and self._last_call:
            self.sleep(wait)
        self._last_call = time.monotonic()


class Embedder:
    """Gemini embeddings with a SQLite cache. Returns None when unavailable so callers fall back to fuzzy."""

    def __init__(self, store: Store, gemini: Any | None):
        self.store = store
        self.gemini = gemini
        self.error: str | None = None

    def embed(self, texts: list[str]) -> list[list[float]] | None:
        if self.gemini is None or not texts:
            return None
        keys = ["emb:" + hashlib.sha1(t.encode()).hexdigest() for t in texts]
        vecs: list[list[float] | None] = [self.store.cache_get(k) for k in keys]
        missing = [i for i, v in enumerate(vecs) if v is None]
        if missing:
            try:
                fresh = self.gemini.embed([texts[i] for i in missing])
            except Exception as e:
                self.error = str(e)[:200]
                return None
            for i, v in zip(missing, fresh):
                vecs[i] = v
                self.store.cache_set(keys[i], v)
        return vecs  # type: ignore[return-value]
