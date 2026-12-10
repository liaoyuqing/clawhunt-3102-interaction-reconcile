from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class OrgScopedMixin:
    """统一业务表字段：id/org_id/site_id/created_at/created_by/updated_at/deleted_at。"""

    id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid(as_uuid=True), nullable=False, index=True)
    site_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid(as_uuid=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, default=utcnow
    )
    created_by: Mapped[str] = mapped_column(sa.String(64), nullable=False, default="system")
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
    deleted_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)


class MemberEnterprise(OrgScopedMixin, Base):
    """会员企业（S2-CRM 主数据在本模块的只读投影）。"""

    __tablename__ = "member_enterprises"

    name: Mapped[str] = mapped_column(sa.String(128), nullable=False)
    legal_name: Mapped[str | None] = mapped_column(sa.String(256), nullable=True)
    name_normalized: Mapped[str] = mapped_column(sa.String(256), nullable=False, index=True)
    status: Mapped[str] = mapped_column(sa.String(16), nullable=False, default="active")
    external_ref: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)


class Follower(OrgScopedMixin, Base):
    """跟进人（业务员）。真实部署由 S2-CRM / S2-IAM 同步，本工程用接口桩查询。"""

    __tablename__ = "followers"

    display_name: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    name_normalized: Mapped[str] = mapped_column(sa.String(128), nullable=False, index=True)
    status: Mapped[str] = mapped_column(sa.String(16), nullable=False, default="active")
    external_ref: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)


class InteractionImportBatch(OrgScopedMixin, Base):
    """一次历史互动记录导入批次。"""

    __tablename__ = "interaction_import_batches"

    source_file: Mapped[str] = mapped_column(sa.String(256), nullable=False)
    source_sha256: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    row_count: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(sa.String(16), nullable=False, default="running")
    started_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, default=utcnow
    )
    finished_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)


class InteractionImportRow(OrgScopedMixin, Base):
    """源文件逐行结果，也是 reconcile() 的唯一输入（可脱离源文件重跑对账）。"""

    __tablename__ = "interaction_import_rows"

    batch_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("interaction_import_batches.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_row_no: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    raw_enterprise_name: Mapped[str] = mapped_column(sa.String(256), nullable=False)
    raw_follower_name: Mapped[str] = mapped_column(sa.String(128), nullable=False)
    raw_method: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    raw_date: Mapped[str] = mapped_column(sa.String(32), nullable=False)
    parsed_date: Mapped[date | None] = mapped_column(sa.Date, nullable=True)
    methods: Mapped[list] = mapped_column(sa.JSON, nullable=False, default=list)
    outcome: Mapped[str] = mapped_column(sa.String(16), nullable=False)
    error_code: Mapped[str | None] = mapped_column(sa.String(32), nullable=True)
    natural_key: Mapped[str | None] = mapped_column(sa.String(64), nullable=True, index=True)
    natural_keys: Mapped[list] = mapped_column(sa.JSON, nullable=False, default=list)
    duplicate_of_row_no: Mapped[int | None] = mapped_column(sa.Integer, nullable=True)
    interaction_ids: Mapped[list] = mapped_column(sa.JSON, nullable=False, default=list)
    pii_types: Mapped[list] = mapped_column(sa.JSON, nullable=False, default=list)
    created_records: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0)
    updated_records: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0)
    unchanged_records: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0)

    __table_args__ = (
        sa.UniqueConstraint("batch_id", "source_row_no", name="uq_import_rows_batch_row"),
    )


class InteractionRecord(OrgScopedMixin, Base):
    """入库后的互动记录（一个源行可能拆成多条，见 import_row_id）。"""

    __tablename__ = "interaction_records"

    enterprise_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("member_enterprises.id"), nullable=False, index=True
    )
    follower_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("followers.id"), nullable=False, index=True
    )
    follow_up_method: Mapped[str] = mapped_column(sa.String(16), nullable=False)
    occurred_on: Mapped[date] = mapped_column(sa.Date, nullable=False, index=True)
    occurred_month: Mapped[str] = mapped_column(sa.String(7), nullable=False, index=True)
    notes: Mapped[str] = mapped_column(sa.Text, nullable=False, default="")
    notes_masked: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, default=False)
    natural_key: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    source_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("interaction_import_batches.id"), nullable=True
    )
    updated_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("interaction_import_batches.id"), nullable=True
    )
    source_row_no: Mapped[int | None] = mapped_column(sa.Integer, nullable=True)
    import_row_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True), nullable=True
    )
    __table_args__ = (
        sa.Index(
            "uq_interaction_records_natural_key",
            "org_id",
            "natural_key",
            unique=True,
            sqlite_where=sa.text("deleted_at IS NULL"),
            postgresql_where=sa.text("deleted_at IS NULL"),
        ),
        sa.Index(
            "ix_interaction_records_org_month_method",
            "org_id",
            "site_id",
            "occurred_month",
            "follow_up_method",
        ),
    )
