"""互动记录对账：会员企业、跟进人、导入批次/逐行结果、互动记录

Revision ID: 0001_interaction_reconcile
Revises:
Create Date: 2026-03-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_interaction_reconcile"
down_revision = None
branch_labels = None
depends_on = None

def org_columns() -> list[sa.Column]:
    """统一业务字段；每次调用返回新的 Column，避免跨表复用同一对象。"""
    return [
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "member_enterprises",
        sa.Column("id", sa.Uuid(), primary_key=True),
        *org_columns(),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("legal_name", sa.String(length=256), nullable=True),
        sa.Column("name_normalized", sa.String(length=256), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("external_ref", sa.String(length=64), nullable=True),
    )
    op.create_index("ix_member_enterprises_org_id", "member_enterprises", ["org_id"])
    op.create_index("ix_member_enterprises_site_id", "member_enterprises", ["site_id"])
    op.create_index(
        "ix_member_enterprises_name_normalized", "member_enterprises", ["name_normalized"]
    )

    op.create_table(
        "followers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        *org_columns(),
        sa.Column("display_name", sa.String(length=64), nullable=False),
        sa.Column("name_normalized", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("external_ref", sa.String(length=64), nullable=True),
    )
    op.create_index("ix_followers_org_id", "followers", ["org_id"])
    op.create_index("ix_followers_site_id", "followers", ["site_id"])
    op.create_index("ix_followers_name_normalized", "followers", ["name_normalized"])

    op.create_table(
        "interaction_import_batches",
        sa.Column("id", sa.Uuid(), primary_key=True),
        *org_columns(),
        sa.Column("source_file", sa.String(length=256), nullable=False),
        sa.Column("source_sha256", sa.String(length=64), nullable=True),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_interaction_import_batches_org_id", "interaction_import_batches", ["org_id"])
    op.create_index("ix_interaction_import_batches_site_id", "interaction_import_batches", ["site_id"])

    op.create_table(
        "interaction_import_rows",
        sa.Column("id", sa.Uuid(), primary_key=True),
        *org_columns(),
        sa.Column(
            "batch_id",
            sa.Uuid(),
            sa.ForeignKey("interaction_import_batches.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_row_no", sa.Integer(), nullable=False),
        sa.Column("raw_enterprise_name", sa.String(length=256), nullable=False),
        sa.Column("raw_follower_name", sa.String(length=128), nullable=False),
        sa.Column("raw_method", sa.String(length=64), nullable=False),
        sa.Column("raw_date", sa.String(length=32), nullable=False),
        sa.Column("parsed_date", sa.Date(), nullable=True),
        sa.Column("methods", sa.JSON(), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("error_code", sa.String(length=32), nullable=True),
        sa.Column("natural_key", sa.String(length=64), nullable=True),
        sa.Column("natural_keys", sa.JSON(), nullable=False),
        sa.Column("duplicate_of_row_no", sa.Integer(), nullable=True),
        sa.Column("interaction_ids", sa.JSON(), nullable=False),
        sa.Column("pii_types", sa.JSON(), nullable=False),
        sa.Column("created_records", sa.Integer(), nullable=False),
        sa.Column("updated_records", sa.Integer(), nullable=False),
        sa.Column("unchanged_records", sa.Integer(), nullable=False),
        sa.UniqueConstraint("batch_id", "source_row_no", name="uq_import_rows_batch_row"),
    )
    op.create_index("ix_interaction_import_rows_org_id", "interaction_import_rows", ["org_id"])
    op.create_index("ix_interaction_import_rows_site_id", "interaction_import_rows", ["site_id"])
    op.create_index("ix_interaction_import_rows_batch_id", "interaction_import_rows", ["batch_id"])
    op.create_index("ix_interaction_import_rows_natural_key", "interaction_import_rows", ["natural_key"])

    op.create_table(
        "interaction_records",
        sa.Column("id", sa.Uuid(), primary_key=True),
        *org_columns(),
        sa.Column(
            "enterprise_id",
            sa.Uuid(),
            sa.ForeignKey("member_enterprises.id"),
            nullable=False,
        ),
        sa.Column("follower_id", sa.Uuid(), sa.ForeignKey("followers.id"), nullable=False),
        sa.Column("follow_up_method", sa.String(length=16), nullable=False),
        sa.Column("occurred_on", sa.Date(), nullable=False),
        sa.Column("occurred_month", sa.String(length=7), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("notes_masked", sa.Boolean(), nullable=False),
        sa.Column("natural_key", sa.String(length=64), nullable=False),
        sa.Column(
            "source_batch_id",
            sa.Uuid(),
            sa.ForeignKey("interaction_import_batches.id"),
            nullable=True,
        ),
        sa.Column(
            "updated_batch_id",
            sa.Uuid(),
            sa.ForeignKey("interaction_import_batches.id"),
            nullable=True,
        ),
        sa.Column("source_row_no", sa.Integer(), nullable=True),
        sa.Column("import_row_id", sa.Uuid(), nullable=True),
    )
    op.create_index("ix_interaction_records_org_id", "interaction_records", ["org_id"])
    op.create_index("ix_interaction_records_site_id", "interaction_records", ["site_id"])
    op.create_index("ix_interaction_records_enterprise_id", "interaction_records", ["enterprise_id"])
    op.create_index("ix_interaction_records_follower_id", "interaction_records", ["follower_id"])
    op.create_index("ix_interaction_records_occurred_on", "interaction_records", ["occurred_on"])
    op.create_index("ix_interaction_records_occurred_month", "interaction_records", ["occurred_month"])
    op.create_index(
        "uq_interaction_records_natural_key",
        "interaction_records",
        ["org_id", "natural_key"],
        unique=True,
        sqlite_where=sa.text("deleted_at IS NULL"),
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_interaction_records_org_month_method",
        "interaction_records",
        ["org_id", "site_id", "occurred_month", "follow_up_method"],
    )


def downgrade() -> None:
    op.drop_table("interaction_records")
    op.drop_table("interaction_import_rows")
    op.drop_table("interaction_import_batches")
    op.drop_table("followers")
    op.drop_table("member_enterprises")
