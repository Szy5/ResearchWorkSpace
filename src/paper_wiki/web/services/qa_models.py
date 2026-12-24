"""Per-application model discovery for single-paper chat only."""

import re
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

import httpx
from openai import OpenAIError

from paper_wiki.core.config import Settings
from paper_wiki.ingestion.agent.loop import _build_openai_client
from paper_wiki.web.schemas.paper import PaperQAModels

# qiqi advertises some routes that reject tool calls. Keep only IDs tested
# with a streamed tool call and a second completion using the tool result.
_QIQI_VERIFIED = {
    "claude-fable-5",
    "claude-fable-5-1",
    "claude-haiku-4-5-20251001",
    "claude-opus-4-5",
    "claude-opus-4-6",
    "claude-opus-4-7",
    "claude-opus-4-8",
    "claude-opus-5",
    "claude-opus-5-5",
    "claude-sonnet-4-6",
    "claude-sonnet-5",
    "claude-sonnet-5-5",
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.5-pro",
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-4-carbon",
    "gemini-4-neon",
    "gpt-4.1-mini",
    "gpt-4o-2024-05-13",
    "gpt-4o-mini",
    "gpt-5.1",
    "gpt-5.6-luna",
    "gpt-5.6-sol",
    "gpt-5.6-terra",
    "gpt-6-astra",
    "gpt-6-luna",
    "gpt-6-sol",
    "gpt-6.1-sol",
    "gpt-6.1-terra",
    "gpt-6.2-astra",
    "gpt-6.2-sol",
    "gpt-6.3-astra",
}

_CHAT_ID = re.compile(r"(?:claude-|gemini-|gpt-\d)[a-zA-Z0-9._-]+")
_NON_CHAT = re.compile(r"(?:^|-)(?:audio|image|tts|realtime|embedding|transcribe|search|live)(?:-|$)")


def _discover(settings: Settings) -> list[str]:
    with _build_openai_client(settings).with_options(max_retries=0, timeout=5) as client:
        ids = {entry.id for entry in client.models.list().data if isinstance(entry.id, str)}
    if urlsplit(settings.base_url or "").hostname in {"api.key77qiqi.xyz", "api.key77qiqi.com"}:
        ids.intersection_update(_QIQI_VERIFIED)
    return sorted(name for name in ids if _CHAT_ID.fullmatch(name) and not _NON_CHAT.search(name))


class QAModelCatalog:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._lock = Lock()
        self._expires = 0.0
        self._models = PaperQAModels(default=settings.model_name, models=[settings.model_name], stale=True)

    def get(self) -> PaperQAModels:
        with self._lock:
            if monotonic() >= self._expires and self.settings.api_key:
                try:
                    names = _discover(self.settings)
                except (OpenAIError, httpx.HTTPError, ValueError, AttributeError, TypeError):
                    # The upstream response can contain credentials or internal URLs.
                    self._models = self._models.model_copy(update={"stale": True})
                    self._expires = monotonic() + 15
                else:
                    default = self.settings.model_name
                    self._models = PaperQAModels(default=default, models=[default, *[n for n in names if n != default]])
                    self._expires = monotonic() + 300
            return self._models
