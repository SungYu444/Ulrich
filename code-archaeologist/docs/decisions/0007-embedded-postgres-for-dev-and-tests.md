# ADR 0007: Embedded PostgreSQL for development and tests without Docker

- Status: Accepted
- Date: 2026-12-09

## Context

The primary development host has no Docker and no PostgreSQL, and installing system services
requires administrator rights. Tests must run against real PostgreSQL (FTS and pgvector are
core behavior; SQLite would not exercise them).

## Decision

The `pgserver` package (real PostgreSQL 16 binaries with pgvector bundled, managed per data
directory) is a development dependency. `scripts/dev_db.py` starts a persistent local instance;
the pytest session starts a throw-away instance unless `TEST_DATABASE_URL` is set (as in CI, where a
`pgvector/pgvector` service container is used). Docker Compose remains the documented path for
full-stack runs on hosts with Docker.

## Consequences

Tests exercise the same SQL as production. Migrations avoid features newer than PostgreSQL 16 /
pgvector 0.6.
