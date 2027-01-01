"""Read-only description of the deployment's privacy-relevant configuration. Never returns secrets or URLs."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.session import get_db
from app.github.oauth import connection_status, resolve_github_token
from app.retrieval.embeddings import is_loopback_url

router = APIRouter(tags=["system"])


@router.get("/system")
def system_info(db: Session = Depends(get_db)) -> dict[str, Any]:
    s = get_settings()
    oauth = connection_status(db)
    llm_base = (s.llm_base_url or (s.ollama_base_url if s.llm_provider == "ollama" else "")).rstrip("/")
    llm_local = bool(llm_base) and is_loopback_url(llm_base)
    emb_remote = s.embedding_provider == "ollama" and not is_loopback_url(s.ollama_base_url)
    return {
        "deployment_mode": s.deployment_mode,
        "api_key_required": s.deployment_mode == "shared",
        "llm": {
            "provider": s.llm_provider,
            "model": s.llm_model if s.llm_provider != "none" else None,
            "endpoint_is_local": llm_local if s.llm_provider != "none" else None,
            "cloud_allowed_by_deployment": s.allow_cloud_llm,
        },
        "embeddings": {
            "provider": s.embedding_provider,
            "model": s.embedding_model if s.embedding_provider in ("fastembed", "ollama") else None,
            "leaves_machine": emb_remote,
            "vector_search": s.vector_search,
        },
        "github": {
            "token_configured": bool(resolve_github_token(db)),
            "oauth_configured": oauth["oauth_configured"],
            "oauth_connected": oauth["connected"],
            "oauth_login": oauth["login"],
        },
        "limits": {"max_request_bytes": s.max_request_bytes, "max_file_bytes": s.max_file_bytes,
                   "max_repo_files": s.max_repo_files},
        "retention": {"investigation_days": s.investigation_retention_days},
    }
