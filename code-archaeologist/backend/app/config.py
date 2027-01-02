"""Environment-based configuration."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_EXCLUDES = (
    ".git/**,node_modules/**,**/node_modules/**,vendor/**,**/vendor/**,dist/**,**/dist/**,"
    "build/**,**/build/**,coverage/**,**/__pycache__/**,.venv/**,**/.venv/**,third_party/**,"
    "**/*.min.js,**/*.map,**/package-lock.json,**/yarn.lock,**/pnpm-lock.yaml,**/*.lock"
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    deployment_mode: Literal["local", "shared"] = "local"
    api_key: SecretStr | None = None
    log_level: str = "INFO"
    log_json: bool = True

    database_url: str = "postgresql+psycopg://archaeologist:archaeologist@localhost:5432/archaeologist"
    db_pool_size: int = 5

    # Comma-separated list of directories under which repositories may be registered.
    allowed_repo_roots: str = ""
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    max_request_bytes: int = 1_000_000

    # Ingestion limits
    max_file_bytes: int = 1_000_000
    max_repo_files: int = 50_000
    max_repo_bytes: int = 1_000_000_000
    max_commits_per_run: int = 50_000
    git_timeout_seconds: int = 300
    git_max_output_bytes: int = 512 * 1024 * 1024
    exclude_patterns: str = DEFAULT_EXCLUDES

    # Worker
    run_worker_in_process: bool = True
    worker_poll_seconds: float = 1.0
    job_stale_seconds: int = 900
    job_max_attempts: int = 3

    # Embeddings / LLM
    embedding_provider: Literal["hash", "fastembed", "ollama", "none"] = "hash"
    # fastembed: Hugging Face id. ollama: Ollama model name such as all-minilm.
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    # exact: sequential cosine scan (current default, stable ranks). hnsw: approximate index.
    vector_search: Literal["exact", "hnsw"] = "exact"
    hnsw_m: int = Field(default=16, ge=2, le=100)
    hnsw_ef_construction: int = Field(default=64, ge=4, le=1000)
    # Must be at least the candidate generator limit (50). Higher values improve recall.
    hnsw_ef_search: int = Field(default=100, ge=50, le=1000)
    llm_provider: Literal["none", "ollama", "openai_compatible"] = "none"
    llm_model: str = "llama3.1"
    llm_base_url: str | None = None
    llm_api_key: SecretStr | None = None
    llm_timeout_seconds: float = 120.0
    # Cap generation so a model that does not emit a stop token cannot run until the context fills.
    llm_max_tokens: int = Field(default=1024, ge=64, le=8192)
    allow_cloud_llm: bool = False
    ollama_base_url: str = "http://localhost:11434"

    # GitHub
    github_token: SecretStr | None = None
    github_client_id: str | None = None
    github_client_secret: SecretStr | None = None
    # Optional separate key for encrypting the stored OAuth token. Defaults to the client secret.
    github_oauth_secret: SecretStr | None = None
    github_oauth_redirect_url: str = "http://127.0.0.1:5173/api/github/oauth/callback"
    github_oauth_frontend_url: str = "http://127.0.0.1:5173/settings"
    github_oauth_scopes: str = "repo"
    github_oauth_base_url: str = "https://github.com"
    github_api_url: str = "https://api.github.com"
    github_max_pages: int = Field(default=50, ge=1)
    github_timeout_seconds: float = 30.0
    # Wait at most this long for a primary/secondary rate-limit reset before failing the sync.
    github_max_rate_wait_seconds: int = Field(default=90, ge=0)
    # Per sync, how many updated PRs get per-PR detail calls (commits, reviews).
    github_max_pr_details: int = Field(default=500, ge=0)

    # Retention
    investigation_retention_days: int = 90

    @model_validator(mode="after")
    def _check_shared_mode(self) -> Settings:
        if self.deployment_mode == "shared" and not (self.api_key and self.api_key.get_secret_value()):
            raise ValueError("DEPLOYMENT_MODE=shared requires API_KEY to be set")
        return self

    @property
    def repo_roots(self) -> list[Path]:
        return [Path(p.strip()).resolve() for p in self.allowed_repo_roots.split(",") if p.strip()]

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def exclude_pattern_list(self) -> list[str]:
        return [p.strip() for p in self.exclude_patterns.split(",") if p.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
