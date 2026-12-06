"""Create versioned corpus and conversation storage.

Revision ID: 0001
Revises:
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ingestion_runs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("airflow_run_id", sa.Text(), nullable=False, unique=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("documents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("chunks", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("manifest_key", sa.Text()),
        sa.Column("error", sa.Text()),
    )
    op.create_table(
        "corpus_versions",
        sa.Column("id", sa.String(32), sa.ForeignKey("ingestion_runs.id"), primary_key=True),
        sa.Column("base_id", sa.String(32), sa.ForeignKey("corpus_versions.id")),
        sa.Column("collection_name", sa.Text(), nullable=False, unique=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("activated_at", sa.DateTime(timezone=True)),
        sa.Column("embedding_model", sa.Text(), nullable=False),
        sa.Column("embedding_dimensions", sa.Integer(), nullable=False),
        sa.Column("chunks_key", sa.Text()),
        sa.Column("chunks_sha256", sa.String(64)),
        sa.Column("quality", postgresql.JSONB()),
        sa.CheckConstraint("status IN ('building','ready','active','failed','retired')", name="corpus_status"),
    )
    op.create_index("one_active_corpus", "corpus_versions", ["status"], unique=True,
                    postgresql_where=sa.text("status = 'active'"))
    op.create_table(
        "documents",
        sa.Column("source_key", sa.Text(), primary_key=True),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("document_no", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("normalized_key", sa.Text(), nullable=False),
        sa.Column("raw_keys", postgresql.JSONB(), nullable=False),
        sa.Column("source_metadata", postgresql.JSONB(), nullable=False),
        sa.Column("crawled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("corpus_id", sa.String(32), sa.ForeignKey("corpus_versions.id"), nullable=False),
    )
    op.create_table(
        "chat_sessions",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("cleared_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "chat_interactions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("session_id", sa.String(128), sa.ForeignKey("chat_sessions.id")),
        sa.Column("corpus_id", sa.String(32), sa.ForeignKey("corpus_versions.id"), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("cache_hit", sa.String(12)),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.clock_timestamp()),
    )
    op.create_index("ix_chat_interactions_session_id", "chat_interactions", ["session_id"])
    op.create_table(
        "answer_sources",
        sa.Column("interaction_id", sa.String(32),
                  sa.ForeignKey("chat_interactions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("position", sa.Integer(), primary_key=True),
        sa.Column("source", postgresql.JSONB(), nullable=False),
    )
    op.create_table(
        "feedback",
        sa.Column("interaction_id", sa.String(32),
                  sa.ForeignKey("chat_interactions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("rating IN (-1, 1)", name="feedback_rating"),
    )


def downgrade():
    for table in ("feedback", "answer_sources", "chat_interactions", "chat_sessions",
                  "documents", "corpus_versions", "ingestion_runs"):
        op.drop_table(table)
