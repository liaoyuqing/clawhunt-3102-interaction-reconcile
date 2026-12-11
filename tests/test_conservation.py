"""条数守恒：源行 + 拆分新增 = 新增 + 更新 + 未变化 + 错误 + 重复。"""
from __future__ import annotations

from uuid import UUID

from sqlalchemy import select

from app.mappers.interaction_record_mapper import InteractionRecordMapper
from app.reconcile import checks
from app.models import InteractionImportRow, InteractionRecord, utcnow
from tests.helpers import check


def _soft_delete(session, record_id: str) -> None:
    """模拟记录事后被软删：库侧回查不到，mapper 计数器却仍是旧值。"""
    record = session.get(InteractionRecord, UUID(record_id))
    assert record is not None
    record.deleted_at = utcnow()
    session.flush()


def test_conservation_exact_numbers(demo):
    conservation = check(demo["report"], "CONSERVATION")
    metrics = conservation["metrics"]
    assert conservation["status"] == "pass"
    assert metrics["source_rows"] == 48
    assert metrics["split_extra"] == 6
    assert metrics["created_records"] == 31
    assert metrics["updated_records"] == 4
    assert metrics["unchanged_records"] == 6
    assert metrics["error_rows"] == 10
    assert metrics["duplicate_rows"] == 3
    assert metrics["left_total"] == 54
    assert metrics["right_total"] == 54
    assert metrics["difference"] == 0
    assert metrics["result_total"] == 41
    # 右侧来自数据库回查，与 mapper 计数器并列且必须一致
    assert metrics["db_records"] == 41
    assert metrics["counter_records"] == 41
    assert metrics["counter_difference"] == 0
    assert conservation["details"]["equation"] == "48 + 6 = 41 + 10 + 3"
    # 逐行：每一行左右各自相等，总量相等才是推论而不是巧合
    assert metrics["row_mismatches"] == 0
    assert metrics["counter_mismatches"] == 0
    assert conservation["details"]["row_mismatches"] == []


def test_conservation_row_identity_holds_per_row(demo, session):
    """逐行验证：入库行 1+(方法数-1) = 记录数；error/duplicate 两侧各 1。"""
    rows = list(
        session.scalars(
            select(InteractionImportRow).where(
                InteractionImportRow.batch_id == demo["batch_id"]
            )
        )
    )
    for row in rows:
        methods = len(row.methods or [])
        if row.outcome in ("create", "update", "unchanged"):
            assert 1 + max(0, methods - 1) == (
                row.created_records + row.updated_records + row.unchanged_records
            ), row.source_row_no
        else:
            assert (row.created_records, row.updated_records, row.unchanged_records) == (
                0,
                0,
                0,
            ), row.source_row_no


def test_conservation_flags_row_level_mismatch(session, demo):
    """软删一条已入库记录：右值来自数据库，逐行检查必须点名该行。"""
    row = session.scalars(
        select(InteractionImportRow).where(
            InteractionImportRow.batch_id == demo["batch_id"],
            InteractionImportRow.outcome == "create",
            InteractionImportRow.created_records == 1,
        ).order_by(InteractionImportRow.source_row_no)
    ).first()
    assert row is not None
    _soft_delete(session, row.interaction_ids[0])
    mapper = InteractionRecordMapper(
        session,
        org_id=demo["org_id"],
        site_id=demo["site_id"],
        as_of=demo["report"]["as_of"],
    )
    report = mapper.reconcile(demo["batch_id"])
    conservation = check(report, "CONSERVATION")
    assert conservation["status"] == "fail"
    assert conservation["metrics"]["row_mismatches"] == 1
    assert conservation["metrics"]["db_records"] == 40
    assert conservation["metrics"]["difference"] == 1
    assert any(
        item["source_row_no"] == row.source_row_no
        for item in conservation["details"]["row_mismatches"]
    )


def test_conservation_catches_systemic_missing_split_record(session, demo):
    """模拟导入器系统性漏写：6 个双方法源行各少写第一条，必须逐行点名这 6 行。"""
    rows = list(
        session.scalars(
            select(InteractionImportRow)
            .where(
                InteractionImportRow.batch_id == demo["batch_id"],
                InteractionImportRow.outcome == "create",
                InteractionImportRow.created_records == 2,
            )
            .order_by(InteractionImportRow.source_row_no)
        )
    )
    assert len(rows) == 6
    for row in rows:
        _soft_delete(session, row.interaction_ids[0])

    mapper = InteractionRecordMapper(
        session,
        org_id=demo["org_id"],
        site_id=demo["site_id"],
        as_of=demo["report"]["as_of"],
    )
    conservation = check(mapper.reconcile(demo["batch_id"]), "CONSERVATION")
    assert conservation["status"] == "fail"
    assert conservation["metrics"]["left_total"] == 54
    assert conservation["metrics"]["right_total"] == 48
    assert conservation["metrics"]["difference"] == 6
    assert conservation["metrics"]["row_mismatches"] == 6
    assert conservation["metrics"]["counter_mismatches"] == 6
    named = {
        item["source_row_no"]
        for item in conservation["details"]["row_mismatches"]
    }
    assert named == {row.source_row_no for row in rows}


def test_outcome_breakdown_matches_report(demo, session):
    counts = demo["report"]["counts"]
    rows = list(
        session.scalars(
            select(InteractionImportRow).where(
                InteractionImportRow.batch_id == demo["batch_id"]
            )
        )
    )
    assert len(rows) == counts["source_rows"]
    # 多方法源行会拆成多条记录，因此按记录数（而非行数）求和。
    assert sum(row.created_records for row in rows) == counts["created_records"]
    assert sum(row.updated_records for row in rows) == counts["updated_records"]
    assert sum(row.unchanged_records for row in rows) == counts["unchanged_records"]
    assert sum(1 for row in rows if row.outcome == "error") == counts["error_rows"]
    assert sum(1 for row in rows if row.outcome == "duplicate") == counts["duplicate_rows"]
    assert all(
        row.outcome == "create" for row in rows if row.created_records > 0
    )
    assert sum(1 for row in rows if row.outcome == "create") == 25
    assert counts["split_extra"] == counts["created_records"] - 25


def test_conservation_fails_when_counts_tampered(session, demo):
    """只改 mapper 计数器、不动库：总量仍平，但交叉校验必须判 fail 并点名该行。"""
    row = session.scalars(
        select(InteractionImportRow).where(
            InteractionImportRow.batch_id == demo["batch_id"],
            InteractionImportRow.created_records > 0,
        ).order_by(InteractionImportRow.source_row_no)
    ).first()
    row.created_records += 1
    session.flush()
    mapper = InteractionRecordMapper(
        session,
        org_id=demo["org_id"],
        site_id=demo["site_id"],
        as_of=demo["report"]["as_of"],
    )
    report = mapper.reconcile(demo["batch_id"])
    conservation = check(report, "CONSERVATION")
    assert conservation["status"] == "fail"
    assert conservation["metrics"]["difference"] == 0
    assert conservation["metrics"]["db_records"] == 41
    assert conservation["metrics"]["counter_records"] == 42
    assert conservation["metrics"]["counter_difference"] == 1
    mismatches = conservation["details"]["counter_mismatches"]
    assert any(
        item["source_row_no"] == row.source_row_no
        and item["counter"] == item["database"] + 1
        for item in mismatches
    )


def test_summarize_matches_reconcile_counts(demo, session):
    mapper = InteractionRecordMapper(
        session,
        org_id=demo["org_id"],
        site_id=demo["site_id"],
    )
    summary = mapper.summarize(demo["batch_id"]).as_dict()
    for key in (
        "source_rows",
        "created_records",
        "updated_records",
        "unchanged_records",
        "error_rows",
        "duplicate_rows",
        "split_extra",
    ):
        assert summary[key] == demo["report"]["counts"][key], key

def test_multi_method_duplicate_row_counts_once_on_both_sides(session, demo):
    """多方法源行被判重复时整行不写记录：左侧仍是 1，split_extra 不计，守恒不被打破。"""
    from app.reconcile.checks import _row_left
    from app.models import InteractionImportRow as Row

    row = Row(
        outcome="duplicate",
        methods=["电话", "微信"],
        created_records=0,
        updated_records=0,
        unchanged_records=0,
    )
    assert _row_left(row) == 1
    assert not row.interaction_ids


def test_row_right_counts_import_rows_from_database(session, demo):
    """error / duplicate 行的右值取自库内 import_rows 统计，不是写死的常量 1。"""
    rows = list(
        session.scalars(
            select(InteractionImportRow).where(
                InteractionImportRow.batch_id == demo["batch_id"]
            )
        )
    )
    per_row, db_total, import_rows_db, db_error_rows, db_duplicate_rows = (
        checks._row_right_from_db(session, rows, demo["batch_id"])
    )
    assert db_total == 41
    assert db_error_rows == 10
    assert db_duplicate_rows == 3
    terminal = {
        row.source_row_no
        for row in rows
        if row.outcome in ("error", "duplicate")
    }
    assert set(import_rows_db) == terminal
    assert all(count == 1 for count in import_rows_db.values())

    victim = next(row for row in rows if row.outcome == "error")
    session.delete(victim)
    session.flush()
    _per_row, _total, after_rows, after_error, _dups = checks._row_right_from_db(
        session, rows, demo["batch_id"]
    )
    assert after_error == 9
    assert after_rows.get(victim.source_row_no) is None
