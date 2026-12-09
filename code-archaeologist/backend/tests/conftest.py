"""Test configuration.

Uses ``TEST_DATABASE_URL`` if set (CI); otherwise starts a throw-away embedded PostgreSQL with
pgvector via ``pgserver`` (ADR 0007). Each test gets clean tables.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent


def _start_embedded() -> tuple[str, object, str]:
    import pgserver

    data_dir = tempfile.mkdtemp(prefix="archaeologist-test-pg-")
    srv = pgserver.get_server(data_dir, cleanup_mode="stop")
    srv.psql("CREATE DATABASE archaeologist_test;")
    url = srv.get_uri("archaeologist_test").replace("postgresql://", "postgresql+psycopg://", 1)
    return url, srv, data_dir


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    url = os.environ.get("TEST_DATABASE_URL")
    srv = data_dir = None
    if not url:
        url, srv, data_dir = _start_embedded()
    os.environ["DATABASE_URL"] = url
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.attributes["database_url"] = url
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")
    yield url
    if srv is not None:
        srv.cleanup()
        shutil.rmtree(data_dir, ignore_errors=True)


@pytest.fixture(scope="session")
def allowed_root() -> Iterator[Path]:
    root = Path(tempfile.mkdtemp(prefix="archaeologist-repos-")).resolve()
    yield root
    shutil.rmtree(root, ignore_errors=True)


@pytest.fixture()
def settings(database_url: str, allowed_root: Path, monkeypatch: pytest.MonkeyPatch):
    from app.config import Settings, get_settings
    from app.db import session as db_session

    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("ALLOWED_REPO_ROOTS", str(allowed_root))
    monkeypatch.setenv("RUN_WORKER_IN_PROCESS", "false")
    monkeypatch.setenv("LOG_JSON", "false")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "hash")
    monkeypatch.setenv("LLM_PROVIDER", "none")
    monkeypatch.setenv("APP_ENV", "test")
    get_settings.cache_clear()
    db_session.reset_engine()
    s = get_settings()
    assert isinstance(s, Settings)
    yield s
    db_session.reset_engine()
    get_settings.cache_clear()


@pytest.fixture()
def clean_db(settings, database_url: str) -> Iterator[None]:
    engine = create_engine(database_url)
    with engine.begin() as conn:
        tables = [r[0] for r in conn.execute(text(
            "SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename <> 'alembic_version'"))]
        if tables:
            conn.execute(text("TRUNCATE " + ", ".join(f'"{t}"' for t in tables) + " CASCADE"))
    engine.dispose()
    yield


@pytest.fixture()
def client(settings, clean_db):
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app(settings)) as c:
        yield c


@pytest.fixture()
def unique_name() -> str:
    return uuid.uuid4().hex[:8]


def _load_fixture_builder():
    import importlib.util

    spec = importlib.util.spec_from_file_location("make_fixture_repo", PROJECT_DIR / "scripts" / "make_fixture_repo.py")
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


@pytest.fixture(scope="session")
def fixture_builder():
    return _load_fixture_builder()


@pytest.fixture()
def fixture_repo(allowed_root: Path, fixture_builder, unique_name: str) -> tuple[Path, dict[str, str]]:
    """A fresh copy of the deterministic fixture repository (safe to mutate) and its named commit SHAs."""
    path = allowed_root / f"notes-{unique_name}"
    shas = fixture_builder.build(path)
    return path, shas
