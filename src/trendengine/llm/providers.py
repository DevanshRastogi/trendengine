"""Free-tier LLM providers over plain REST (no SDK churn): Gemini and Groq, plus Gemini embeddings."""

from __future__ import annotations

import time
from typing import Protocol

from ..core.config import Settings, secret
from ..core.http import Http


class ProviderUnavailable(RuntimeError):
    pass


class LLMProvider(Protocol):
    name: str

    def complete(self, system: str, prompt: str, temperature: float) -> str: ...


class Gemini:
    name = "gemini"
    BASE = "https://generativelanguage.googleapis.com/v1beta"

    def __init__(self, http: Http, settings: Settings):
        self.http = http
        self.model = settings.llm.gemini_model
        self.embed_model = settings.llm.gemini_embedding_model

    def _key(self) -> str:
        k = secret("GEMINI_API_KEY")
        if not k:
            raise ProviderUnavailable("GEMINI_API_KEY not set")
        return k

    def complete(self, system: str, prompt: str, temperature: float) -> str:
        data = self.http.post_json(
            f"{self.BASE}/models/{self.model}:generateContent",
            headers={"x-goog-api-key": self._key()},
            json={
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": temperature, "responseMimeType": "application/json"},
            },
            timeout=120,
        )
        try:
            parts = data["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError) as e:
            raise RuntimeError(f"Gemini returned no content: {str(data)[:200]}") from e
        return "".join(p.get("text", "") for p in parts)

    EMBED_BATCH = 80
    EMBED_PAUSE = 61.0  # free tier counts each text as a request; one batch per minute stays under the cap

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self.EMBED_BATCH):
            if i:
                time.sleep(self.EMBED_PAUSE)
            batch = texts[i:i + self.EMBED_BATCH]
            data = self.http.post_json(
                f"{self.BASE}/models/{self.embed_model}:batchEmbedContents",
                headers={"x-goog-api-key": self._key()},
                json={"requests": [{"model": f"models/{self.embed_model}",
                                    "content": {"parts": [{"text": t}]},
                                    "taskType": "CLUSTERING"} for t in batch]},
                timeout=60,
            )
            out += [e["values"] for e in data["embeddings"]]
        return out

    def ping(self) -> str:
        # a real (tiny) generation: listing model metadata passes even for models you can't use
        self.complete("Reply with JSON.", 'Return {"ok": true}', 0)
        return f"ok ({self.model})"


class Groq:
    name = "groq"
    URL = "https://api.groq.com/openai/v1/chat/completions"

    def __init__(self, http: Http, settings: Settings):
        self.http = http
        self.model = settings.llm.groq_model

    def _key(self) -> str:
        k = secret("GROQ_API_KEY")
        if not k:
            raise ProviderUnavailable("GROQ_API_KEY not set")
        return k

    def complete(self, system: str, prompt: str, temperature: float) -> str:
        data = self.http.post_json(
            self.URL,
            headers={"Authorization": f"Bearer {self._key()}"},
            json={
                "model": self.model,
                "temperature": temperature,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": system + "\nRespond with JSON only."},
                             {"role": "user", "content": prompt}],
            },
            timeout=120,
        )
        return data["choices"][0]["message"]["content"]

    def ping(self) -> str:
        self.complete("Reply with JSON.", 'Return {"ok": true} as json', 0)
        return f"ok ({self.model})"


def build_providers(http: Http, settings: Settings) -> list[LLMProvider]:
    registry = {"gemini": Gemini, "groq": Groq}
    return [registry[n](http, settings) for n in settings.llm.providers if n in registry]
