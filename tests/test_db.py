"""Database tests: the migration, role permissions and hybrid_search().

They need a throwaway local Postgres with pgvector, given as DATABASE_URL (CI starts one as a
service container). Without DATABASE_URL they are skipped. The setup DROPS the `rag` schema, so
it refuses to run unless the database host is localhost.
"""

import os
import shutil
import subprocess
import sys
from urllib.parse import urlparse

import psycopg
import pytest

pytestmark = pytest.mark.db

URL = os.getenv("DATABASE_URL", "")
if not URL:
    pytest.skip("DATABASE_URL not set", allow_module_level=True)
if urlparse(URL).hostname not in ("localhost", "127.0.0.1"):
    pytest.exit("refusing to run database tests against a non-local DATABASE_URL", returncode=2)


def migrate(*args):
    return subprocess.run(
        [sys.executable, "scripts/migrate.py", "--url-env", "DATABASE_URL", *args],
        capture_output=True,
        text=True,
    )


def vec(a, b):
    """A 384-number vector that is (a, b) in the first two places and 0 elsewhere."""
    return "[" + ",".join(map(str, [a, b] + [0] * 382)) + "]"


@pytest.fixture(scope="module")
def conn():
    with psycopg.connect(URL, autocommit=True) as c:
        c.execute("drop schema if exists rag cascade")
        yield c
        c.execute("drop schema if exists rag cascade")


@pytest.fixture(scope="module")
def migrated(conn):
    first, second = migrate(), migrate()
    assert first.returncode == 0, first.stderr
    assert "[applied] 0001_init.sql" in first.stdout
    assert "[ok]      0001_init.sql (already applied)" in second.stdout
    return conn


@pytest.fixture(scope="module")
def demo(migrated):
    """The five demo chunks from step 5c: B is closest in meaning but has no keyword match."""
    c = migrated
    c.execute(
        "insert into rag.labels (set_id, version, brand, generic, form, owner, labeler) "
        "values ('demo', 1, 'Demo', 'x', 'x', 'x', '0000')"
    )
    rows = [
        ("A", "Wegovy", "Wegovy dosage escalation schedule: 0.25 mg then 0.5 mg", vec(0.8, 0.6)),
        ("B", "Ozempic", "Start at 0.25 mg once weekly and titrate every 4 weeks", vec(1, 0.05)),
        ("C", "Wegovy", "Wegovy escalation ends at the maintenance dosage", vec(0.2, 1)),
        ("D", "Wegovy", "Acute pancreatitis has been observed", vec(0, 1)),
        (
            "E",
            "Wegovy",
            "If a Wegovy escalation dose is missed, resume the schedule",
            vec(0.9, 0.3),
        ),
    ]
    for chunk_id, brand, content, emb in rows:
        c.execute(
            "insert into rag.label_chunks (chunk_id, set_id, version, brand, generic, form, "
            "section, section_title, part, chunk_index, heading, content, embedding) values "
            "(%s, 'demo', 1, %s, 'x', 'x', 's', 's', 'text', 0, %s, %s, %s)",
            (chunk_id, brand, brand, content, emb),
        )
    return c


def search(c, text, k=5, **kw):
    extra = "".join(f", {name} => %({name})s" for name in kw)
    sql = (
        "select chunk_id, keyword_rank, vector_rank, score "
        f"from rag.hybrid_search(%(text)s, %(emb)s::vector, %(k)s{extra})"
    )
    return c.execute(sql, {"text": text, "emb": vec(1, 0), "k": k, **kw}).fetchall()


# --- Migration -------------------------------------------------------------------------------


def test_migration_creates_tables_and_indexes(migrated):
    names = {
        r[0] for r in migrated.execute("select indexname from pg_indexes where schemaname='rag'")
    }
    assert {"label_chunks_embedding_idx", "label_chunks_fts_idx"} <= names


def test_migration_refuses_an_edited_file(migrated, tmp_path):
    shutil.copy("supabase/migrations/0001_init.sql", tmp_path)
    with (tmp_path / "0001_init.sql").open("a") as f:
        f.write("\n-- edited after being applied\n")
    result = migrate("--dir", str(tmp_path))
    assert result.returncode == 1
    assert "changed after it was applied" in result.stderr


# --- Roles -----------------------------------------------------------------------------------


def as_role(c, role, sql, params=None):
    c.execute(f"set role {role}")
    try:
        c.execute(sql, params)
    finally:
        c.execute("reset role")


def test_reader_can_search_but_not_write(demo):
    as_role(demo, "rag_reader", "select * from rag.hybrid_search('x', %s::vector)", (vec(1, 0),))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        as_role(demo, "rag_reader", "delete from rag.label_chunks")


def test_writer_can_write_rows_but_not_create_tables(demo):
    as_role(demo, "rag_writer", "update rag.labels set owner = owner where set_id = 'demo'")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        as_role(demo, "rag_writer", "create table rag.sneaky (x int)")


def test_ungranted_role_cannot_see_the_schema(demo):
    demo.execute("drop role if exists fake_anon")
    demo.execute("create role fake_anon nologin")
    try:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            as_role(demo, "fake_anon", "select count(*) from rag.label_chunks")
    finally:
        demo.execute("drop role fake_anon")


# --- hybrid_search ---------------------------------------------------------------------------


def test_rrf_prefers_chunks_found_by_both_searches(demo):
    rows = search(demo, "Wegovy escalation")
    order = [r[0] for r in rows]
    assert order[:3] == ["E", "C", "A"]  # found by keyword and vector search
    b = next(r for r in rows if r[0] == "B")
    assert b[1] is None and b[2] == 1  # B: vector rank 1, no keyword match
    assert b[3] == pytest.approx(1 / 51)  # only the vector term of the RRF score
    e = rows[0]
    assert e[3] == pytest.approx(1 / (50 + e[1]) + 1 / (50 + e[2]))


def test_brand_filter(demo):
    assert [r[0] for r in search(demo, "Wegovy escalation", brand_filter="Ozempic")] == ["B"]


def test_all_mode_requires_every_word_any_mode_does_not(demo):
    question = "What is the Wegovy dose escalation schedule?"
    all_hits = {r[0] for r in search(demo, question) if r[1] is not None}
    any_hits = {r[0] for r in search(demo, question, match_mode="any") if r[1] is not None}
    assert all_hits == {"E"}  # A says "dosage", not "dose", so it drops out
    assert "A" in any_hits and any_hits > all_hits


def test_deleting_a_label_removes_its_chunks(demo):
    demo.execute("insert into rag.labels values ('gone', 1, null, 'b', 'g', 'f', 'o', '1')")
    demo.execute(
        "insert into rag.label_chunks (chunk_id, set_id, version, brand, generic, form, section, "
        "section_title, part, chunk_index, heading, content, embedding) values "
        "('G', 'gone', 1, 'b', 'g', 'f', 's', 's', 'text', 0, 'h', 'c', %s)",
        (vec(1, 1),),
    )
    demo.execute("delete from rag.labels where set_id = 'gone'")
    assert (
        demo.execute("select count(*) from rag.label_chunks where chunk_id='G'").fetchone()[0] == 0
    )
