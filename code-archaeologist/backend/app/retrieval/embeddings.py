"""Embedding providers.

* ``hash`` (default): deterministic, offline feature-hashing of word/identifier tokens and word
  bigrams into 384 dimensions (L2-normalised). It captures lexical overlap including identifier
  sub-words, *not* deep semantics; it exists so vector retrieval works with zero downloads.
* ``fastembed``: local ONNX model (optional extra ``archaeologist[fastembed]``); the model is
  downloaded once from Hugging Face, after which no data leaves the machine.
* ``ollama``: local Ollama ``/api/embed``. A non-local Ollama URL is refused unless
  ``ALLOW_CLOUD_LLM=true`` because repository text would leave the machine.
  ``host.docker.internal`` is treated as local: Compose uses it to reach Ollama on the Docker host.
  ``EMBEDDING_MODEL`` must be an Ollama model name (for example ``all-minilm``), not the
  fastembed Hugging Face id.
* ``none``: disables the vector candidate generator.
"""

from __future__ import annotations

import hashlib
import ipaddress
import math
import re
from functools import lru_cache
from typing import Protocol
from urllib.parse import urlparse

import httpx

from app.config import Settings, get_settings
from app.errors import AppError

HASH_DIM = 384
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_]*|\d+")
_CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
_STOP = frozenset("""a an and are as at be but by for from has have how i if in into is it its of on or
so that the their then there these this to was we were what when where which who why will with
you your does did do not no can should would could""".split())


class Embedder(Protocol):
    model_id: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...


def tokens(text: str) -> list[str]:
    out: list[str] = []
    for w in _WORD.findall(text):
        lw = w.lower()
        parts = [p.lower() for seg in w.split("_") for p in _CAMEL.findall(seg)] if not w.isdigit() else []
        if lw not in _STOP:
            out.append(lw)
        if len(parts) > 1:
            out.extend(p for p in parts if p not in _STOP)
    return out


class HashEmbedder:
    model_id = f"hash-v1-{HASH_DIM}"

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * HASH_DIM
        toks = tokens(text[:20000])
        feats = toks + [f"{a} {b}" for a, b in zip(toks, toks[1:], strict=False)]
        for f in feats:
            h = hashlib.blake2b(f.encode(), digest_size=8).digest()
            idx = int.from_bytes(h[:4], "little") % HASH_DIM
            v[idx] += 1.0 if h[4] & 1 else -1.0
        norm = math.sqrt(sum(x * x for x in v))
        return [x / norm for x in v] if norm else v

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]


class FastEmbedEmbedder:
    def __init__(self, model: str) -> None:
        try:
            from fastembed import TextEmbedding  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise AppError("EMBEDDING_PROVIDER=fastembed requires the optional 'fastembed' package",
                           code="embedding_unavailable") from exc
        self._model = TextEmbedding(model_name=model)
        self.model_id = f"fastembed:{model}"

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [list(map(float, v)) for v in self._model.embed(texts)]


def is_loopback_url(url: str) -> bool:
    """True when the URL stays on this machine, including the Docker host alias."""
    host = (urlparse(url).hostname or "").lower()
    # localhost and host.docker.internal (Compose → Docker host) are local.
    if host in {"localhost", "host.docker.internal"}:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class OllamaEmbedder:
    def __init__(self, settings: Settings) -> None:
        if not is_loopback_url(settings.ollama_base_url) and not settings.allow_cloud_llm:
            raise AppError("Non-local Ollama URL refused: set ALLOW_CLOUD_LLM=true to send repository text off-host",
                           code="remote_ai_not_allowed")
        self._url = settings.ollama_base_url.rstrip("/") + "/api/embed"
        self._model = settings.embedding_model
        self._timeout = settings.llm_timeout_seconds
        self.model_id = f"ollama:{self._model}"

    def embed(self, texts: list[str]) -> list[list[float]]:
        r = httpx.post(self._url, json={"model": self._model, "input": texts}, timeout=self._timeout,
                       follow_redirects=False)
        try:
            payload = r.json()
        except ValueError:
            payload = None
        if r.status_code >= 400:
            detail = ""
            if isinstance(payload, dict) and payload.get("error"):
                detail = str(payload["error"])
            elif r.text:
                detail = r.text[:300]
            hint = ""
            if r.status_code == 404:
                hint = (f" Set EMBEDDING_MODEL to an installed Ollama embedding model "
                        f"(got {self._model!r}; the fastembed default BAAI/bge-small-en-v1.5 is not an Ollama name).")
            raise AppError(f"Ollama embed failed ({r.status_code}): {detail or r.reason_phrase}.{hint}",
                           code="embedding_unavailable")
        if not isinstance(payload, dict) or "embeddings" not in payload:
            raise AppError("Ollama embed response missing embeddings", code="embedding_unavailable")
        return payload["embeddings"]


@lru_cache
def _cached(provider: str, model: str) -> Embedder | None:
    settings = get_settings()
    if provider == "none":
        return None
    if provider == "hash":
        return HashEmbedder()
    if provider == "fastembed":
        return FastEmbedEmbedder(model)
    return OllamaEmbedder(settings)


def get_embedder() -> Embedder | None:
    s = get_settings()
    return _cached(s.embedding_provider, s.embedding_model)
