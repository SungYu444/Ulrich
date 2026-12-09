"""Starts a persistent local PostgreSQL (with pgvector) for development when Docker is unavailable.

Usage (from backend/):  uv run python ../scripts/dev_db.py [--data-dir DIR] [--stop]

Prints the DATABASE_URL to use. The server keeps running after this script exits.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

DEFAULT_DIR = Path(__file__).resolve().parent.parent / ".data" / "pg"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DIR)
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--database", default="archaeologist")
    args = parser.parse_args()
    if not args.database.isidentifier():
        print("--database must be a simple identifier", file=sys.stderr)
        return 2
    try:
        import pgserver
    except ImportError:
        print("pgserver is not installed; run `uv sync` in backend/ first.", file=sys.stderr)
        return 1
    args.data_dir.mkdir(parents=True, exist_ok=True)
    srv = pgserver.get_server(str(args.data_dir), cleanup_mode=None)
    if args.stop:
        srv.cleanup()
        print("stopped")
        return 0
    exists = srv.psql(f"SELECT 1 FROM pg_database WHERE datname = '{args.database}';")  # noqa: S608 (validated identifier)
    if "1 row" not in exists:
        srv.psql(f'CREATE DATABASE "{args.database}";')
    srv.psql("CREATE EXTENSION IF NOT EXISTS vector;")
    uri = srv.get_uri(args.database).replace("postgresql://", "postgresql+psycopg://", 1)
    print(uri)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
