"""ingest completeness: archive tree, OCR/segment provenance, per-case document identity

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-27

* ``documents`` gains parent_id (archive tree), member_path, archive_depth, expected_members,
  n_segments, ocr_pages, pages_needing_ocr, ocr_confidence, ingest_revision (all nullable).
* ``chunks`` gains page_end, para_label_*, ordinal_*, page_pos_*, sheet, row_*, source, ocr_confidence.
* ``documents.source_url`` is unique per case (``uq_documents_case_source_url``) instead of
  globally, so one file can live in two cases.

The downgrade restores the global unique only when no source_url is shared across cases;
otherwise it raises (it never deletes data).
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

DOC_COLUMNS = (
    "parent_id",
    "member_path",
    "archive_depth",
    "expected_members",
    "n_segments",
    "ocr_pages",
    "pages_needing_ocr",
    "ocr_confidence",
    "ingest_revision",
)
CHUNK_COLUMNS = (
    "page_end",
    "para_label_start",
    "para_label_end",
    "ordinal_start",
    "ordinal_end",
    "page_pos_start",
    "page_pos_end",
    "sheet",
    "row_start",
    "row_end",
    "source",
    "ocr_confidence",
)


def _unique_source_url_constraints(conn) -> list[str]:
    """Names of single-column UNIQUE constraints on documents(source_url) (looked up, not assumed)."""
    rows = conn.execute(
        sa.text(
            """
            SELECT c.conname
            FROM pg_constraint c
            JOIN pg_class t ON t.oid = c.conrelid
            JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = ANY (c.conkey)
            WHERE t.relname = 'documents' AND c.contype = 'u'
              AND array_length(c.conkey, 1) = 1 AND a.attname = 'source_url'
            """
        )
    )
    return [r[0] for r in rows]


def upgrade() -> None:
    conn = op.get_bind()

    # documents: identity
    for name in _unique_source_url_constraints(conn):
        op.drop_constraint(name, "documents", type_="unique")
    op.create_unique_constraint("uq_documents_case_source_url", "documents", ["case_id", "source_url"])

    # documents: new columns
    op.add_column(
        "documents",
        sa.Column("parent_id", UUID(as_uuid=True), sa.ForeignKey("documents.id", ondelete="CASCADE")),
    )
    op.add_column("documents", sa.Column("member_path", sa.Text))
    op.add_column("documents", sa.Column("archive_depth", sa.SmallInteger))
    op.add_column("documents", sa.Column("expected_members", sa.Integer))
    op.add_column("documents", sa.Column("n_segments", sa.Integer))
    op.add_column("documents", sa.Column("ocr_pages", sa.Integer))
    op.add_column("documents", sa.Column("pages_needing_ocr", sa.Integer))
    op.add_column("documents", sa.Column("ocr_confidence", sa.Float))
    op.add_column("documents", sa.Column("ingest_revision", sa.SmallInteger))
    op.create_index("ix_documents_parent_id", "documents", ["parent_id"])

    # chunks
    op.add_column("chunks", sa.Column("page_end", sa.Integer))
    op.add_column("chunks", sa.Column("para_label_start", sa.Text))
    op.add_column("chunks", sa.Column("para_label_end", sa.Text))
    op.add_column("chunks", sa.Column("ordinal_start", sa.Integer))
    op.add_column("chunks", sa.Column("ordinal_end", sa.Integer))
    op.add_column("chunks", sa.Column("page_pos_start", sa.Integer))
    op.add_column("chunks", sa.Column("page_pos_end", sa.Integer))
    op.add_column("chunks", sa.Column("sheet", sa.Text))
    op.add_column("chunks", sa.Column("row_start", sa.Integer))
    op.add_column("chunks", sa.Column("row_end", sa.Integer))
    op.add_column("chunks", sa.Column("source", sa.Text))
    op.add_column("chunks", sa.Column("ocr_confidence", sa.Float))
    op.create_check_constraint(
        "ck_chunks_source", "chunks", "source IS NULL OR source IN ('text', 'ocr', 'mixed')"
    )


def downgrade() -> None:
    conn = op.get_bind()
    shared = conn.execute(
        sa.text("SELECT count(*) FROM (SELECT 1 FROM documents GROUP BY source_url HAVING count(*) > 1) s")
    ).scalar()
    if shared:
        raise RuntimeError(
            f"cannot downgrade 0005: {shared} source_url value(s) appear in more than one row "
            "(the same file in two cases). Remove or re-ingest the duplicates first; "
            "nothing was changed."
        )

    op.drop_constraint("ck_chunks_source", "chunks", type_="check")
    for col in reversed(CHUNK_COLUMNS):
        op.drop_column("chunks", col)

    op.drop_index("ix_documents_parent_id", table_name="documents")
    for col in reversed(DOC_COLUMNS):
        op.drop_column("documents", col)  # dropping parent_id also drops its FK

    op.drop_constraint("uq_documents_case_source_url", "documents", type_="unique")
    op.create_unique_constraint("documents_source_url_key", "documents", ["source_url"])
