# ADR 0002: Database-backed job queue

- Status: Accepted
- Date: 2026-12-09

## Context

Indexing and GitHub sync must run outside the HTTP request lifecycle and survive restarts.

## Decision

Jobs are rows in `jobs` (`queued → running → succeeded | failed`). Workers claim work with
`SELECT … FOR UPDATE SKIP LOCKED`, record a heartbeat, and write progress JSON and error text.
Jobs whose heartbeat is older than a timeout are re-queued (bounded attempts). Only one active
job per repository and kind is allowed (enforced by a partial unique index).

## Consequences

- Durable and observable via SQL and `GET /index-status` without additional infrastructure.
- Polling interval adds a small latency (default 1 s). A dedicated queue can replace it later
  behind the same `jobs` service interface if load requires.
