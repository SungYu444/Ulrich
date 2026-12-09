# ADR 0001: Stack and monorepo layout

- Status: Accepted
- Date: 2026-12-09

## Context

The project needs a Python backend (Git, Tree-sitter, retrieval), a browser UI, and a single
relational store that also supports full-text and vector search.

## Decision

- One repository (`code-archaeologist/`) with `backend/` (FastAPI, SQLAlchemy 2, Alembic, Pydantic v2,
  managed by `uv`), `frontend/` (React, TypeScript, Vite, Tailwind CSS), `docs/`, `scripts/`, `tests/`.
- PostgreSQL is the only stateful service: relational data, `tsvector` full-text search, and
  pgvector similarity search live in the same database.
- A single backend process type; the indexing worker can run inside the API process (development)
  or as `python -m app.worker` (separate process), both using the same DB-backed job table.

## Consequences

- No Redis, broker, or microservices. Operational surface is one database plus one Python service.
- Throughput is limited by a single Postgres instance, which is adequate for per-team usage.
