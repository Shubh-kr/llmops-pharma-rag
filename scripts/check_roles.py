"""Live check that the database roles can do what they should, and nothing more.

Usage (from your laptop, after `make migrate`):
  uv run --env-file .env python scripts/check_roles.py

Connects as rag_reader (SUPABASE_DB_URL) and rag_writer (SUPABASE_DB_URL_INGEST). Every write
attempt happens inside a transaction that is rolled back, so nothing is left behind. Prints only
[ok] / [fail] / [skip] lines, never the connection strings. Exits 1 if any check fails.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable

import psycopg
from psycopg import errors

from llmops_pharma_rag.config import redact

ZERO_ISH = "[" + ",".join(["0.1"] * 384) + "]"  # any valid 384-number vector
results: list[bool] = []


def report(ok: bool, message: str) -> None:
    results.append(ok)
    print(f"[{'ok' if ok else 'fail'}]   {message}")


def allowed(conn: psycopg.Connection, label: str, action: Callable[[], object]) -> None:
    """The action must succeed. It is rolled back afterwards."""
    try:
        with conn.transaction(force_rollback=True):
            action()
        report(True, f"{label}: allowed")
    except psycopg.Error as e:
        report(False, f"{label}: expected to be allowed, got {type(e).__name__}")


def refused(conn: psycopg.Connection, label: str, action: Callable[[], object]) -> None:
    """The action must fail with a permission error."""
    try:
        with conn.transaction(force_rollback=True):
            action()
        report(False, f"{label}: expected 'permission denied' but it worked")
    except errors.InsufficientPrivilege:
        report(True, f"{label}: refused, as it should be")
    except psycopg.Error as e:
        report(False, f"{label}: expected 'permission denied', got {type(e).__name__}")


def check_reader(url: str) -> None:
    with psycopg.connect(url, connect_timeout=15, autocommit=True) as c:
        user = c.execute("select current_user").fetchone()[0]
        report(user == "rag_reader", f"reader connects as {user!r} (expected 'rag_reader')")
        allowed(
            c,
            "reader calls rag.hybrid_search()",
            lambda: c.execute(
                "select count(*) from rag.hybrid_search('semaglutide', %s::vector)", (ZERO_ISH,)
            ).fetchone(),
        )
        refused(
            c,
            "reader inserts a label",
            lambda: c.execute(
                "insert into rag.labels (set_id, version, brand, generic, form, owner, labeler) "
                "values ('role-check', 1, 'x', 'x', 'x', 'x', '0')"
            ),
        )
        refused(c, "reader deletes chunks", lambda: c.execute("delete from rag.label_chunks"))


def check_writer(url: str) -> None:
    with psycopg.connect(url, connect_timeout=15, autocommit=True) as c:
        user = c.execute("select current_user").fetchone()[0]
        report(user == "rag_writer", f"writer connects as {user!r} (expected 'rag_writer')")
        allowed(
            c,
            "writer inserts and deletes a label",
            lambda: (
                c.execute(
                    "insert into rag.labels (set_id, version, brand, generic, form, owner, "
                    "labeler) values ('role-check', 1, 'x', 'x', 'x', 'x', '0')"
                ),
                c.execute("delete from rag.labels where set_id = 'role-check'"),
            ),
        )
        refused(c, "writer creates a table", lambda: c.execute("create table rag.sneaky (x int)"))
        refused(c, "writer drops a table", lambda: c.execute("drop table rag.label_chunks"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Check rag_reader and rag_writer permissions.")
    parser.add_argument("--reader-env", default="SUPABASE_DB_URL")
    parser.add_argument("--writer-env", default="SUPABASE_DB_URL_INGEST")
    args = parser.parse_args()

    for name, env, check in (
        ("reader", args.reader_env, check_reader),
        ("writer", args.writer_env, check_writer),
    ):
        url = os.getenv(env)
        if not url:
            print(f"[skip]  {name}: {env} is not set")
            continue
        try:
            check(url)
        except (psycopg.OperationalError, psycopg.ProgrammingError) as e:  # bad URL or login
            report(False, f"{name}: could not connect: {redact(str(e), url)}; check {env}")

    if not results:
        print("nothing checked")
        return 1
    print(f"\n{sum(results)} of {len(results)} checks passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
