"""Apply SQL migrations from supabase/migrations/ in order, once each.

Usage:
  make migrate                                   # Supabase, owner URL from .env
  DATABASE_URL=postgresql://... uv run python scripts/migrate.py --url-env DATABASE_URL
  ... --dry-run                                  # list what would be applied

Each file runs in one transaction together with its row in rag.schema_migrations, so a failed
migration leaves nothing behind. Applied files are recorded with a checksum; editing one after it
was applied is an error (add a new numbered file instead). The connection URL is a secret: it is
read from an environment variable and never printed.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from pathlib import Path

import psycopg

from llmops_pharma_rag.config import redact

MIGRATIONS_DIR = Path("supabase/migrations")

BOOKKEEPING = """
create schema if not exists rag;
create table if not exists rag.schema_migrations (
    filename    text primary key,
    sha256      text not null,
    applied_at  timestamptz not null default now()
);
"""


def checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply pending SQL migrations.")
    parser.add_argument(
        "--url-env",
        default="SUPABASE_DB_URL_ADMIN",
        help="environment variable holding the owner connection URL",
    )
    parser.add_argument("--dry-run", action="store_true", help="list pending files, apply none")
    parser.add_argument("--dir", type=Path, default=MIGRATIONS_DIR, help="migrations folder")
    args = parser.parse_args()

    url = os.getenv(args.url_env)
    if not url:
        print(f"error: environment variable {args.url_env} is not set", file=sys.stderr)
        return 1
    files = sorted(args.dir.glob("*.sql"))

    # autocommit: each `with conn.transaction()` below is then a real, separate transaction.
    try:
        conn = psycopg.connect(url, connect_timeout=15, autocommit=True)
    except psycopg.Error as e:  # the message can contain the URL, password included
        print(
            f"error: could not connect ({type(e).__name__}): {redact(str(e), url)}", file=sys.stderr
        )
        return 1
    with conn:
        conn.execute(BOOKKEEPING)
        rows = conn.execute("select filename, sha256 from rag.schema_migrations").fetchall()
        applied = dict(rows)

        for path in files:
            if path.name in applied:
                if applied[path.name] != checksum(path):
                    print(f"error: {path.name} changed after it was applied", file=sys.stderr)
                    return 1
                print(f"[ok]      {path.name} (already applied)")
                continue
            if args.dry_run:
                print(f"[pending] {path.name}")
                continue
            with conn.transaction():
                conn.execute(path.read_text())
                conn.execute(
                    "insert into rag.schema_migrations (filename, sha256) values (%s, %s)",
                    (path.name, checksum(path)),
                )
            print(f"[applied] {path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
