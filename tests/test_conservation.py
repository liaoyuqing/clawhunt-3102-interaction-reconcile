"""条数守恒：源行 + 拆分新增 = 新增 + 更新 + 未变化 + 错误 + 重复。"""
from __future__ import annotations

from sqlalchemy import select

from app.mappers.interaction_record_mapper import InteractionRecordMapper
from app.models import InteractionImportRow
from tests.helpers import check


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
    assert conservation["details"]["equation"] == "48 + 6 = 31 + 4 + 6 + 10 + 3"
    # 逐行恒等式：总量相等必须由每一行各自相等推出，而不是巧合
    assert metrics["row_mismatches"] == 0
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
    """把某一入库行的记录数改成与方法数不符，逐行检查必须点名该行。"""
    row = session.scalars(
        select(InteractionImportRow).where(
            InteractionImportRow.batch_id == demo["batch_id"],
            InteractionImportRow.outcome == "create",
            InteractionImportRow.created_records == 2,
        )
    ).first()
    assert row is not None
    row.created_records = 1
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
    assert conservation["metrics"]["row_mismatches"] >= 1
    assert any(
        item["source_row_no"] == row.source_row_no
        for item in conservation["details"]["row_mismatches"]
    )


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
    row = session.scalars(
        select(InteractionImportRow).where(
            InteractionImportRow.batch_id == demo["batch_id"],
            InteractionImportRow.created_records > 0,
        )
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
    assert conservation["metrics"]["difference"] == -1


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
    from app.reconcile.checks import _row_sides
    from app.models import InteractionImportRow as Row

    row = Row(
        outcome="duplicate",
        methods=["电话", "微信"],
        created_records=0,
        updated_records=0,
        unchanged_records=0,
    )
    left, right = _row_sides(row)
    assert (left, right) == (1, 1)
    assert left == 1 + max(0, len(row.methods) - 1) - max(0, len(row.methods) - 1)
