"""Migration 0005: new columns, per-case document identity, safe downgrade."""

import uuid

import asyncpg
import pytest

from tests.test_migration_0003 import alembic, connect, empty_db  # noqa: F401  (fixture reuse)

DOC_COLS = {
    "parent_id", "member_path", "archive_depth", "expected_members", "n_segments", "ocr_pages",
    "pages_needing_ocr", "ocr_confidence", "ingest_revision",
}
CHUNK_COLS = {
    "page_end", "para_label_start", "para_label_end", "ordinal_start", "ordinal_end",
    "page_pos_start", "page_pos_end", "sheet", "row_start", "row_end", "source", "ocr_confidence",
}


async def columns(conn, table):
    return {r["column_name"] for r in await conn.fetch(
        "select column_name from information_schema.columns where table_name=$1", table)}


async def test_0005_upgrade_downgrade_upgrade(empty_db):  # noqa: F811
    url = empty_db.render_as_string(hide_password=False)
    assert alembic(url, "upgrade", "0004").returncode == 0
    conn = await connect(empty_db)
    assert not (DOC_COLS & await columns(conn, "documents"))
    case_id = uuid.uuid4()
    await conn.execute("insert into cases (id, notice_number) values ($1, 'T-1')", case_id)
    await conn.execute(
        "insert into documents (id, case_id, source_url) values ($1,$2,'u1')", uuid.uuid4(), case_id)
    await conn.close()

    r = alembic(url, "upgrade", "head")
    assert r.returncode == 0, r.stderr
    conn = await connect(empty_db)
    assert DOC_COLS <= await columns(conn, "documents")
    assert CHUNK_COLS <= await columns(conn, "chunks")
    # the old global unique is gone, the per-case one exists, parent_id is indexed
    cons = {r["conname"] for r in await conn.fetch(
        "select conname from pg_constraint where conrelid='documents'::regclass and contype='u'")}
    assert cons == {"uq_documents_case_source_url"}
    idx = {r["indexname"] for r in await conn.fetch(
        "select indexname from pg_indexes where tablename='documents'")}
    assert "ix_documents_parent_id" in idx
    # chunks.source CHECK
    doc_id = await conn.fetchval("select id from documents where source_url='u1'")
    ins = ("insert into chunks (document_id, case_id, para_start, para_end, text, embedding, source) "
           "values ($1,$2,1,1,'t',$3::vector,$4)")
    vec = "[" + ",".join(["0"] * 384) + "]"
    await conn.execute(ins, doc_id, case_id, vec, "ocr")
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(ins, doc_id, case_id, vec, "bogus")
    # parent_id cascades
    child = uuid.uuid4()
    await conn.execute(
        "insert into documents (id, case_id, source_url, parent_id) values ($1,$2,'u2',$3)",
        child, case_id, doc_id)
    await conn.execute("delete from documents where id=$1", doc_id)
    assert await conn.fetchval("select count(*) from documents where id=$1", child) == 0
    await conn.execute(
        "insert into documents (id, case_id, source_url) values ($1,$2,'u1')", uuid.uuid4(), case_id)
    await conn.close()

    r = alembic(url, "downgrade", "-1")
    assert r.returncode == 0, r.stderr
    conn = await connect(empty_db)
    assert not (DOC_COLS & await columns(conn, "documents"))
    assert not (CHUNK_COLS & await columns(conn, "chunks"))
    assert await conn.fetchval("select count(*) from documents") == 1  # data kept
    other = uuid.uuid4()
    await conn.execute("insert into cases (id, notice_number) values ($1, 'T-2')", other)
    with pytest.raises(asyncpg.UniqueViolationError):  # the global unique is back
        await conn.execute(
            "insert into documents (id, case_id, source_url) values ($1,$2,'u1')", uuid.uuid4(), other)
    await conn.close()

    assert alembic(url, "upgrade", "head").returncode == 0
    cur = alembic(url, "current")
    assert "0005" in cur.stdout + cur.stderr


async def test_0005_same_url_allowed_in_two_cases_not_twice_in_one(empty_db):  # noqa: F811
    url = empty_db.render_as_string(hide_password=False)
    assert alembic(url, "upgrade", "head").returncode == 0
    conn = await connect(empty_db)
    a, b = uuid.uuid4(), uuid.uuid4()
    await conn.execute("insert into cases (id, notice_number) values ($1,'A'), ($2,'B')", a, b)
    ins = "insert into documents (id, case_id, source_url) values ($1,$2,'shared')"
    await conn.execute(ins, uuid.uuid4(), a)
    await conn.execute(ins, uuid.uuid4(), b)
    with pytest.raises(asyncpg.UniqueViolationError):
        await conn.execute(ins, uuid.uuid4(), a)
    await conn.close()

    # downgrade is refused (not silently lossy) while a URL is shared; nothing is changed
    r = alembic(url, "downgrade", "-1")
    assert r.returncode != 0 and "more than one row" in (r.stdout + r.stderr)
    conn = await connect(empty_db)
    assert await conn.fetchval("select count(*) from documents") == 2
    await conn.close()
