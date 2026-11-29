"""AI providers: Google Gemini (cloud, user key) and Ollama (local models)."""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

import httpx

from werepair.ai.secrets import get_secret

log = logging.getLogger(__name__)


class AIError(Exception):
    """Provider not configured, unreachable or returned an error."""


@dataclass
class ChatMessage:
    role: str      # "user" | "assistant"
    content: str


class AIProvider(ABC):
    name: str = ""
    label: str = ""
    local: bool = False

    @abstractmethod
    def status(self) -> dict[str, Any]:
        """{'configured': bool, 'detail': str, ...}"""

    @abstractmethod
    def chat(self, system: str, messages: list[ChatMessage]) -> str:
        """Return the assistant reply."""


class GeminiProvider(AIProvider):
    name = "gemini"
    label = "Google Gemini"
    BASE = "https://generativelanguage.googleapis.com/v1beta"

    def __init__(self, model: str = "gemini-flash-latest", client: httpx.Client | None = None) -> None:
        self.model = model or "gemini-flash-latest"
        self._client = client

    def _key(self) -> str | None:
        return get_secret("gemini_api_key")

    def status(self) -> dict[str, Any]:
        has = bool(self._key())
        return {"configured": has, "model": self.model,
                "detail": "API key stored in the system keyring" if has else "Add your Gemini API key in Settings"}

    def chat(self, system: str, messages: list[ChatMessage]) -> str:
        key = self._key()
        if not key:
            raise AIError("No Gemini API key. Add one in Settings.")
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "model" if m.role == "assistant" else "user", "parts": [{"text": m.content}]}
                         for m in messages],
        }
        client = self._client or httpx.Client(timeout=90)
        try:
            r = client.post(f"{self.BASE}/models/{self.model}:generateContent", json=body,
                            headers={"x-goog-api-key": key, "Content-Type": "application/json"})
        except httpx.HTTPError as exc:
            raise AIError(f"Could not reach Gemini: {exc}") from exc
        finally:
            if self._client is None:
                client.close()
        if r.status_code != 200:
            try:
                msg = r.json().get("error", {}).get("message", r.text)
            except ValueError:
                msg = r.text
            raise AIError(f"Gemini error {r.status_code}: {msg[:300]}")
        data = r.json()
        try:
            parts = data["candidates"][0]["content"]["parts"]
            return "".join(p.get("text", "") for p in parts).strip()
        except (KeyError, IndexError) as exc:
            reason = (data.get("promptFeedback") or {}).get("blockReason") or "empty response"
            raise AIError(f"Gemini returned no answer ({reason}).") from exc


class OllamaProvider(AIProvider):
    name = "ollama"
    label = "Ollama (local)"
    local = True

    def __init__(self, base_url: str = "http://127.0.0.1:11434", model: str = "llama3.2",
                 client: httpx.Client | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._client = client

    def _get(self) -> httpx.Client:
        return self._client or httpx.Client(timeout=180)

    def models(self) -> list[str]:
        client = self._get()
        try:
            r = client.get(f"{self.base_url}/api/tags", timeout=3)
            r.raise_for_status()
            return [m["name"] for m in r.json().get("models", [])]
        finally:
            if self._client is None:
                client.close()

    def status(self) -> dict[str, Any]:
        try:
            models = self.models()
        except Exception:  # noqa: BLE001
            return {"configured": False, "model": self.model, "models": [],
                    "detail": f"Ollama is not running at {self.base_url}"}
        ok = any(m == self.model or m.split(":")[0] == self.model for m in models)
        return {"configured": ok, "model": self.model, "models": models,
                "detail": "Running locally - data never leaves this PC" if ok else
                f"Model '{self.model}' not found. Run: ollama pull {self.model}"}

    def chat(self, system: str, messages: list[ChatMessage]) -> str:
        body = {"model": self.model, "stream": False,
                "messages": [{"role": "system", "content": system}] + [{"role": m.role, "content": m.content} for m in messages]}
        client = self._get()
        try:
            r = client.post(f"{self.base_url}/api/chat", json=body)
            r.raise_for_status()
            return (r.json().get("message") or {}).get("content", "").strip()
        except httpx.HTTPError as exc:
            raise AIError(f"Ollama error: {exc}") from exc
        finally:
            if self._client is None:
                client.close()


def make_provider(name: str, settings: dict[str, Any]) -> AIProvider:
    if name == "gemini":
        return GeminiProvider(model=settings.get("gemini_model") or "gemini-flash-latest")
    if name == "ollama":
        return OllamaProvider(base_url=settings.get("ollama_url") or "http://127.0.0.1:11434",
                              model=settings.get("ollama_model") or "llama3.2")
    raise AIError(f"Unknown AI provider {name!r}")
