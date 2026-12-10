from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..crm_stub import CrmDirectory, CrmStub
from ..models import (
    InteractionImportBatch,
    InteractionImportRow,
    InteractionRecord,
    utcnow,
)
from ..natural_key import build_natural_key
from ..normalize import month_key, normalize_methods, parse_follow_up_date
from ..pii import residual_pii, scrub_text, suspect_pii
from .source_rows import SourceRow, read_source_file

OUTCOME_CREATE = "create"
OUTCOME_UPDATE = "update"
OUTCOME_UNCHANGED = "unchanged"
OUTCOME_ERROR = "error"
OUTCOME_DUPLICATE = "duplicate"
PERSISTED_OUTCOMES = (OUTCOME_CREATE, OUTCOME_UPDATE, OUTCOME_UNCHANGED)

ERROR_MISSING_FIELD = "MISSING_FIELD"
ERROR_INVALID_DATE = "INVALID_DATE"
ERROR_UNKNOWN_METHOD = "UNKNOWN_METHOD"
ERROR_ORPHAN_ENTERPRISE = "ORPHAN_ENTERPRISE"
ERROR_UNMATCHED_FOLLOWER = "UNMATCHED_FOLLOWER"
ERROR_PII_VARIANT = "PII_VARIANT"
ERROR_PII_RESIDUAL = "PII_RESIDUAL"


@dataclass(frozen=True)
class BatchSummary:
    batch_id: UUID
    source_file: str
    source_rows: int
    created_records: int
    updated_records: int
    unchanged_records: int
    error_rows: int
    duplicate_rows: int
    split_extra: int

    def as_dict(self) -> dict:
        return {
            "batch_id": str(self.batch_id),
            "source_file": self.source_file,
            "source_rows": self.source_rows,
            "created_records": self.created_records,
            "updated_records": self.updated_records,
            "unchanged_records": self.unchanged_records,
            "error_rows": self.error_rows,
            "duplicate_rows": self.duplicate_rows,
            "split_extra": self.split_extra,
        }


class InteractionRecordMapper:
    """历史互动记录映射器；reconcile() 是对账钩子，可独立于导入重跑。"""

    def __init__(
        self,
        session: Session,
        *,
        org_id: UUID,
        site_id: UUID,
        created_by: str = "legacy-import",
        crm: CrmDirectory | None = None,
        as_of: date | None = None,
    ) -> None:
        self.session = session
        self.org_id = org_id
        self.site_id = site_id
        self.created_by = created_by
        self.crm = crm or CrmStub(session, org_id, site_id)
        self.as_of = as_of or date.today()

    # ------------------------------------------------------------------ 导入
    def map_batch(
        self,
        rows: list[SourceRow],
        *,
        source_file: str,
        file_sha256: str | None = None,
    ) -> InteractionImportBatch:
        batch = InteractionImportBatch(
            org_id=self.org_id,
            site_id=self.site_id,
            created_by=self.created_by,
            source_file=source_file,
            source_sha256=file_sha256,
            row_count=len(rows),
            status="running",
            started_at=utcnow(),
        )
        self.session.add(batch)
        self.session.flush()

        seen: dict[str, int] = {}
        for row in rows:
            self._map_row(batch, row, seen)

        batch.status = "completed"
        batch.finished_at = utcnow()
        self.session.flush()
        return batch

    def map_file(self, path: str | Path) -> InteractionImportBatch:
        rows, _text, sha = read_source_file(path)
        return self.map_batch(rows, source_file=Path(path).name, file_sha256=sha)

    def _map_row(
        self, batch: InteractionImportBatch, row: SourceRow, seen: dict[str, int]
    ) -> None:
        parsed_date = parse_follow_up_date(row.date_raw)
        methods, unknown = normalize_methods(row.method_raw)
        # 变体扫描必须先于替换：在**原始原文**上做 NFKC + 去数字分隔符的二次扫描，
        # 否则 138 0013 8000 会先被严格模式替换成 [手机号] 013 8000，变体再也看不见。
        pii_variants = suspect_pii(row.notes)
        scrubbed_notes, pii_types = scrub_text(row.notes)

        result = InteractionImportRow(
            org_id=self.org_id,
            site_id=self.site_id,
            created_by=self.created_by,
            batch_id=batch.id,
            source_row_no=row.row_no,
            raw_enterprise_name=row.enterprise_name,
            raw_follower_name=row.follower_name,
            raw_method=row.method_raw,
            raw_date=row.date_raw,
            parsed_date=parsed_date,
            methods=methods if not unknown else [],
            outcome=OUTCOME_ERROR,
            pii_types=pii_types,
        )

        def fail(code: str) -> None:
            result.outcome = OUTCOME_ERROR
            result.error_code = code
            self.session.add(result)

        if not (
            row.enterprise_name and row.follower_name and row.method_raw and row.date_raw
        ):
            fail(ERROR_MISSING_FIELD)
            return
        if parsed_date is None:
            fail(ERROR_INVALID_DATE)
            return
        if not methods or unknown:
            fail(ERROR_UNKNOWN_METHOD)
            return
        if pii_variants:
            fail(ERROR_PII_VARIANT)
            return
        # 兜底：脱敏后仍有白名单外的长数字串/邮箱串，说明正则没覆盖到，整行拒收。
        if not pii_variants and residual_pii(scrubbed_notes):
            fail(ERROR_PII_RESIDUAL)
            return

        enterprise_id = self.crm.resolve_enterprise(row.enterprise_name)
        if enterprise_id is None:
            fail(ERROR_ORPHAN_ENTERPRISE)
            return
        follower_id = self.crm.resolve_follower(row.follower_name)
        if follower_id is None:
            fail(ERROR_UNMATCHED_FOLLOWER)
            return

        keys = [
            build_natural_key(enterprise_id, follower_id, parsed_date, method)
            for method in methods
        ]
        result.natural_keys = keys
        for key in keys:
            if key in seen:
                result.outcome = OUTCOME_DUPLICATE
                result.natural_key = key
                result.duplicate_of_row_no = seen[key]
                self.session.add(result)
                return

        created = updated = unchanged = 0
        interaction_ids: list[str] = []
        for method, key in zip(methods, keys):
            existing = self.session.scalar(
                select(InteractionRecord).where(
                    InteractionRecord.org_id == self.org_id,
                    InteractionRecord.site_id == self.site_id,
                    InteractionRecord.natural_key == key,
                    InteractionRecord.deleted_at.is_(None),
                )
            )
            if existing is None:
                record = InteractionRecord(
                    org_id=self.org_id,
                    site_id=self.site_id,
                    created_by=self.created_by,
                    enterprise_id=enterprise_id,
                    follower_id=follower_id,
                    follow_up_method=method,
                    occurred_on=parsed_date,
                    occurred_month=month_key(parsed_date),
                    notes=scrubbed_notes,
                    notes_masked=bool(pii_types),
                    natural_key=key,
                    source_batch_id=batch.id,
                    source_row_no=row.row_no,
                )
                self.session.add(record)
                self.session.flush()
                interaction_ids.append(str(record.id))
                created += 1
            else:
                interaction_ids.append(str(existing.id))
                if existing.notes != scrubbed_notes:
                    existing.notes = scrubbed_notes
                    existing.notes_masked = existing.notes_masked or bool(pii_types)
                    existing.updated_batch_id = batch.id
                    existing.updated_at = utcnow()
                    updated += 1
                else:
                    unchanged += 1

        for key in keys:
            seen[key] = row.row_no

        result.outcome = (
            OUTCOME_CREATE
            if created
            else OUTCOME_UPDATE
            if updated
            else OUTCOME_UNCHANGED
        )
        result.natural_key = keys[0]
        result.interaction_ids = interaction_ids
        result.created_records = created
        result.updated_records = updated
        result.unchanged_records = unchanged
        self.session.add(result)

    # ---------------------------------------------------------------- 对账钩子
    def reconcile(
        self,
        batch_id: UUID,
        *,
        as_of: date | None = None,
        report_path: str | Path | None = None,
        xlsx_path: str | Path | None = None,
    ) -> dict:
        """对账钩子：从批次逐行结果重建 7 项检查，可选输出 JSON 与 xlsx。"""
        from ..reconcile.checks import build_report
        from ..reconcile.workbook import write_reconciliation_workbook

        batch = self.session.get(InteractionImportBatch, batch_id)
        if batch is None:
            raise ValueError(f"批次不存在: {batch_id}")
        effective_as_of = as_of or self.as_of
        if isinstance(effective_as_of, str):
            effective_as_of = date.fromisoformat(effective_as_of)
        report = build_report(
            self.session,
            batch,
            as_of=effective_as_of,
            org_id=self.org_id,
            site_id=self.site_id,
        )
        if report_path is not None:
            target = Path(report_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        if xlsx_path is not None:
            Path(xlsx_path).parent.mkdir(parents=True, exist_ok=True)
            write_reconciliation_workbook(report, xlsx_path)
        return report

    # ------------------------------------------------------------------ 统计
    def summarize(self, batch_id: UUID) -> BatchSummary:
        batch = self.session.get(InteractionImportBatch, batch_id)
        if batch is None:
            raise ValueError(f"批次不存在: {batch_id}")
        rows = list(
            self.session.scalars(
                select(InteractionImportRow).where(
                    InteractionImportRow.batch_id == batch_id
                )
            )
        )
        persisted = [r for r in rows if r.outcome in PERSISTED_OUTCOMES]
        return BatchSummary(
            batch_id=batch_id,
            source_file=batch.source_file,
            source_rows=len(rows),
            created_records=sum(r.created_records for r in rows),
            updated_records=sum(r.updated_records for r in rows),
            unchanged_records=sum(r.unchanged_records for r in rows),
            error_rows=sum(1 for r in rows if r.outcome == OUTCOME_ERROR),
            duplicate_rows=sum(1 for r in rows if r.outcome == OUTCOME_DUPLICATE),
            split_extra=sum(max(0, len(r.methods or []) - 1) for r in persisted),
        )
