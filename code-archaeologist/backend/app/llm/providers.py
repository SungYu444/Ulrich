"""Optional LLM narrators. The LLM only rephrases a pre-built, cited evidence set; it never decides confidence.

Providers:
* ``ollama``: local Ollama ``/api/chat`` (JSON mode).
* ``openai_compatible``: any ``/v1/chat/completions`` endpoint (OpenAI, vLLM, LM Studio, llama.cpp server).

A non-local endpoint receives repository content, so it is refused unless the deployment sets
``ALLOW_CLOUD_LLM=true`` *and* the repository has ``allow_cloud_llm`` *and* the request opts in.
Loopback URLs and ``host.docker.internal`` (Compose to the Docker host) are local.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import Settings, get_settings
from app.errors import AppError
from app.retrieval.embeddings import is_loopback_url

ChatFn = Callable[[list[dict[str, str]]], str]


@dataclass
class LLMClient:
    provider: str
    model: str
    base_url: str
    is_local: bool
    chat: ChatFn

    @property
    def label(self) -> str:
        return f"{self.provider}:{self.model}"


def _http(settings: Settings, transport: httpx.BaseTransport | None) -> httpx.Client:
    # Never follow redirects: a redirect could move repository content to an unapproved host.
    return httpx.Client(timeout=settings.llm_timeout_seconds, follow_redirects=False, transport=transport)


def build_llm(settings: Settings | None = None, *, repo_allows_cloud: bool = False, request_consent: bool = False,
              transport: httpx.BaseTransport | None = None) -> LLMClient:
    s = settings or get_settings()
    if s.llm_provider == "none":
        raise AppError("No LLM provider is configured (LLM_PROVIDER=none); use the deterministic narrator.",
                       code="llm_not_configured", status_code=400)
    base = (s.llm_base_url or (s.ollama_base_url if s.llm_provider == "ollama" else "")).rstrip("/")
    if not base.startswith(("http://", "https://")):
        raise AppError("LLM_BASE_URL must be an http(s) URL", code="llm_not_configured", status_code=400)
    local = is_loopback_url(base)
    if not local and not (s.allow_cloud_llm and repo_allows_cloud and request_consent):
        raise AppError("Refusing to send repository content to a non-local LLM endpoint. This requires "
                       "ALLOW_CLOUD_LLM=true, the repository's allow_cloud_llm flag, and allow_cloud_llm=true "
                       "on the request.", code="remote_ai_not_allowed", status_code=403)
    key = s.llm_api_key.get_secret_value() if s.llm_api_key else None
    model = s.llm_model

    if s.llm_provider == "ollama":
        def chat(messages: list[dict[str, str]]) -> str:
            with _http(s, transport) as c:
                r = c.post(f"{base}/api/chat", json={"model": model, "messages": messages, "stream": False,
                                                     "format": "json",
                                                     "options": {"temperature": 0, "num_predict": s.llm_max_tokens}})
                r.raise_for_status()
                return r.json()["message"]["content"]
    else:
        def chat(messages: list[dict[str, str]]) -> str:
            headers = {"Authorization": f"Bearer {key}"} if key else {}
            with _http(s, transport) as c:
                r = c.post(f"{base}/chat/completions", headers=headers,
                           json={"model": model, "messages": messages, "temperature": 0,
                                 "max_tokens": s.llm_max_tokens,
                                 "response_format": {"type": "json_object"}})
                r.raise_for_status()
                return r.json()["choices"][0]["message"]["content"]

    return LLMClient(provider=s.llm_provider, model=model, base_url=base, is_local=local, chat=chat)


def parse_json_object(text: str) -> dict[str, Any]:
    """Parses the first JSON object in a model reply (tolerates code fences / leading prose)."""
    start = text.find("{")
    if start < 0:
        raise ValueError("no JSON object in LLM reply")
    obj, _ = json.JSONDecoder().raw_decode(text[start:])
    if not isinstance(obj, dict):
        raise ValueError("LLM reply is not a JSON object")
    return obj
