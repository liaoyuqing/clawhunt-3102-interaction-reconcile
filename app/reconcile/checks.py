from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..mappers.interaction_record_mapper import (
    ERROR_ORPHAN_ENTERPRISE,
    ERROR_UNMATCHED_FOLLOWER,
    OUTCOME_DUPLICATE,
    OUTCOME_ERROR,
    PERSISTED_OUTCOMES,
)
from ..models import (
    InteractionImportBatch,
    InteractionImportRow,
    InteractionRecord,
    MemberEnterprise,
)
from ..natural_key import short_key
from ..normalize import METHOD_LABELS, month_key
from ..pii import detect_pii

CHECK_CODES = [
    "CONSERVATION",
    "FOLLOWUP_METHOD_MONTH_MATRIX",
    "ORPHAN_INTERACTIONS",
    "UNMATCHED_FOLLOWERS",
    "PII_IN_NOTES",
    "MEMBER_COVERAGE",
    "NATURAL_KEY_COLLISION",
]

CHECK_TITLES = {
    "CONSERVATION": "互动条数守恒",
    "FOLLOWUP_METHOD_MONTH_MATRIX": "跟进方式 × 月份矩阵",
    "ORPHAN_INTERACTIONS": "孤儿互动",
    "UNMATCHED_FOLLOWERS": "跟进人未匹配",
    "PII_IN_NOTES": "正文脱敏",
    "MEMBER_COVERAGE": "会员企业互动覆盖",
    "NATURAL_KEY_COLLISION": "自然键碰撞",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value else None


def _counts(rows: list[InteractionImportRow]) -> dict[str, int]:
    persisted = [r for r in rows if r.outcome in PERSISTED_OUTCOMES]
    return {
        "source_rows": len(rows),
        "created_records": sum(r.created_records for r in rows),
        "updated_records": sum(r.updated_records for r in rows),
        "unchanged_records": sum(r.unchanged_records for r in rows),
        "error_rows": sum(1 for r in rows if r.outcome == OUTCOME_ERROR),
        "duplicate_rows": sum(1 for r in rows if r.outcome == OUTCOME_DUPLICATE),
        "split_extra": sum(max(0, len(r.methods or []) - 1) for r in persisted),
    }


def _check(
    code: str, status: str, summary: str, metrics: dict, details: dict | None = None
) -> dict:
    return {
        "order": CHECK_CODES.index(code) + 1,
        "code": code,
        "title": CHECK_TITLES[code],
        "status": status,
        "summary": summary,
        "metrics": metrics,
        "details": details or {},
    }


def build_report(
    session: Session,
    batch: InteractionImportBatch,
    *,
    as_of: date,
    org_id=None,
    site_id=None,
) -> dict[str, Any]:
    rows = list(
        session.scalars(
            select(InteractionImportRow)
            .where(InteractionImportRow.batch_id == batch.id)
            .order_by(InteractionImportRow.source_row_no)
        )
    )
    ctx = {
        "session": session,
        "batch": batch,
        "rows": rows,
        "counts": _counts(rows),
        "as_of": as_of,
        "org_id": org_id or batch.org_id,
        "site_id": site_id or batch.site_id,
    }
    checks = [
        check_conservation(ctx),
        check_followup_month_matrix(ctx),
        check_orphan_interactions(ctx),
        check_unmatched_followers(ctx),
        check_pii_in_notes(ctx),
        check_member_coverage(ctx),
        check_natural_key_collisions(ctx),
    ]
    statuses = [c["status"] for c in checks]
    overall = "fail" if "fail" in statuses else "warn" if "warn" in statuses else "pass"
    return {
        "report_version": "1.0",
        "generated_at": _now(),
        "as_of": as_of.isoformat(),
        "org_id": str(ctx["org_id"]),
        "site_id": str(ctx["site_id"]),
        "batch_id": str(batch.id),
        "source_file": batch.source_file,
        "source_sha256": batch.source_sha256,
        "check_count": len(checks),
        "check_codes": [c["code"] for c in checks],
        "overall_status": overall,
        "counts": ctx["counts"],
        "checks": checks,
    }


# 1) 互动条数守恒
def _row_sides(row: InteractionImportRow) -> tuple[int, int]:
    """单行两侧应等值：入库行 = 方法数（每个方法一条记录），未入库行 = 1。"""
    methods = len(row.methods or [])
    if row.outcome in PERSISTED_OUTCOMES:
        left = 1 + max(0, methods - 1)          # 源行本身 + 多方法拆分
        right = (
            row.created_records + row.updated_records + row.unchanged_records
        )
        return left, right
    return 1, 1                                  # error / duplicate：两侧各计 1


def check_conservation(ctx: dict) -> dict:
    c = ctx["counts"]
    rows = ctx["rows"]
    # 逐行恒等式先成立，总量才不是巧合：任何一行的左/右不等都直接判 fail。
    pairs = [(row.source_row_no, *_row_sides(row)) for row in rows]
    row_mismatches = [
        {"source_row_no": no, "left": left, "right": right}
        for no, left, right in pairs
        if left != right
    ]
    left = sum(left for _no, left, _right in pairs)
    right = sum(right for _no, _left, right in pairs)
    difference = left - right
    status = "pass" if difference == 0 and not row_mismatches else "fail"
    summary = (
        f"源文件 {c['source_rows']} 行 + 拆分新增 {c['split_extra']} 条 = 入库结果合计 {right} 条"
        if difference == 0
        else f"条数不守恒，差额 {difference}"
    )
    return _check(
        "CONSERVATION",
        status,
        summary,
        {
            **c,
            "left_total": left,
            "right_total": right,
            "difference": difference,
            "result_total": c["created_records"] + c["updated_records"] + c["unchanged_records"],
            "row_mismatches": len(row_mismatches),
        },
        {
            "equation": (
                f"{c['source_rows']} + {c['split_extra']} = "
                f"{c['created_records']} + {c['updated_records']} + "
                f"{c['unchanged_records']} + {c['error_rows']} + {c['duplicate_rows']}"
            ),
            "note": (
                "逐行恒等：入库行 1 + (方法数 - 1) = 方法数 = created + updated + unchanged；"
                "error/duplicate 行两侧各计 1。总量相等是逐行相等的推论，不是巧合。"
            ),
            "row_mismatches": row_mismatches[:20],
        },
    )


def _matrix_source(
    rows: list[InteractionImportRow],
) -> Counter[tuple[str, str]]:
    counter: Counter[tuple[str, str]] = Counter()
    for row in rows:
        if row.outcome not in PERSISTED_OUTCOMES or not row.parsed_date:
            continue
        for method in row.methods or []:
            counter[(method, month_key(row.parsed_date))] += 1
    return counter


# 2) 跟进方式 × 月份矩阵
def check_followup_month_matrix(ctx: dict) -> dict:
    session = ctx["session"]
    rows = ctx["rows"]
    persisted = [r for r in rows if r.outcome in PERSISTED_OUTCOMES]
    keys = sorted({key for r in persisted for key in (r.natural_keys or [])})

    db_rows: list[InteractionRecord] = []
    if keys:
        db_rows = list(
            session.scalars(
                select(InteractionRecord).where(
                    InteractionRecord.org_id == ctx["org_id"],
                    InteractionRecord.site_id == ctx["site_id"],
                    InteractionRecord.deleted_at.is_(None),
                    InteractionRecord.natural_key.in_(keys),
                )
            )
        )

    source = _matrix_source(persisted)
    database: Counter[tuple[str, str]] = Counter(
        (row.follow_up_method, row.occurred_month) for row in db_rows
    )
    months = sorted({month for _method, month in source} | {row.occurred_month for row in db_rows})
    present_methods = {method for method, _month in source} | {
        row.follow_up_method for row in db_rows
    }
    methods = [code for code in METHOD_LABELS if code in present_methods]
    methods += sorted(present_methods - set(methods))

    method_details = []
    drift = []
    cells = 0
    for method in methods:
        cells_detail: dict[str, dict[str, int]] = {}
        source_total = database_total = 0
        for month in months:
            expected = source.get((method, month), 0)
            actual = database.get((method, month), 0)
            cells += 1
            source_total += expected
            database_total += actual
            cells_detail[month] = {"source": expected, "database": actual}
            if expected != actual:
                drift.append(
                    {
                        "method": method,
                        "method_label": METHOD_LABELS.get(method, method),
                        "month": month,
                        "source": expected,
                        "database": actual,
                        "difference": actual - expected,
                    }
                )
        method_details.append(
            {
                "method": method,
                "label": METHOD_LABELS.get(method, method),
                "cells": cells_detail,
                "source_total": source_total,
                "database_total": database_total,
            }
        )

    status = "pass" if not drift else "fail"
    source_total = sum(source.values())
    database_total = sum(database.values())
    summary = (
        f"{cells} 格逐格一致，源文件 {source_total} 条 = 入库 {database_total} 条"
        if not drift
        else f"{len(drift)} 格不一致，源文件 {source_total} 条 / 入库 {database_total} 条"
    )
    return _check(
        "FOLLOWUP_METHOD_MONTH_MATRIX",
        status,
        summary,
        {
            "cells": cells,
            "mismatched_cells": len(drift),
            "source_total": source_total,
            "database_total": database_total,
            "records_checked": len(db_rows),
        },
        {
            "months": months,
            "methods": method_details,
            "drift": drift,
            "note": "源文件侧仅统计成功入库的行（新增/更新/未变化），多方法行按方法展开。",
        },
    )


# 3) 孤儿互动
def check_orphan_interactions(ctx: dict) -> dict:
    orphans = [r for r in ctx["rows"] if r.error_code == ERROR_ORPHAN_ENTERPRISE]
    details = [
        {
            "row_no": r.source_row_no,
            "enterprise_name": r.raw_enterprise_name,
            "follow_up_date": r.raw_date,
            "method": r.raw_method,
            "follower_name": r.raw_follower_name,
            "reason": "企业名称在会员企业中无匹配",
        }
        for r in orphans
    ]
    status = "warn" if orphans else "pass"
    summary = (
        f"{len(orphans)} 条孤儿互动已列入清单（{', '.join(str(r['row_no']) for r in details)} 行）"
        if orphans
        else "未发现孤儿互动"
    )
    return _check(
        "ORPHAN_INTERACTIONS",
        status,
        summary,
        {"orphan_count": len(orphans), "rows": [d["row_no"] for d in details]},
        {"items": details, "note": "孤儿互动未入库，需人工补录企业或确认线索来源。"},
    )


# 4) 跟进人未匹配
def check_unmatched_followers(ctx: dict) -> dict:
    unmatched = [r for r in ctx["rows"] if r.error_code == ERROR_UNMATCHED_FOLLOWER]
    grouped: dict[str, list[InteractionImportRow]] = defaultdict(list)
    for row in unmatched:
        grouped[row.raw_follower_name].append(row)

    items = []
    for name, group in sorted(grouped.items(), key=lambda pair: (-len(pair[1]), pair[0])):
        dates = sorted(_iso(r.parsed_date) for r in group if r.parsed_date)
        items.append(
            {
                "follower_name": name,
                "count": len(group),
                "row_nos": sorted(r.source_row_no for r in group),
                "last_date": dates[-1] if dates else None,
            }
        )
    status = "warn" if items else "pass"
    summary = (
        f"{len(items)} 个跟进人未匹配，共 {sum(i['count'] for i in items)} 行"
        if items
        else "全部跟进人均已匹配"
    )
    return _check(
        "UNMATCHED_FOLLOWERS",
        status,
        summary,
        {"unmatched_names": len(items), "unmatched_rows": len(unmatched)},
        {"items": items, "note": "按源文件原始姓名汇总；未匹配行未入库。"},
    )


# 5) 正文脱敏
def check_pii_in_notes(ctx: dict) -> dict:
    rows = ctx["rows"]
    pii_rows = [r for r in rows if r.pii_types]
    type_counts: Counter[str] = Counter()
    for row in pii_rows:
        type_counts.update(row.pii_types)

    stored: list[InteractionRecord] = []
    keys = sorted({key for r in rows for key in (r.natural_keys or [])})
    if keys:
        stored = list(
            ctx["session"].scalars(
                select(InteractionRecord).where(
                    InteractionRecord.org_id == ctx["org_id"],
                    InteractionRecord.site_id == ctx["site_id"],
                    InteractionRecord.natural_key.in_(keys),
                )
            )
        )
    leak_rows: list[int] = []
    for record in stored:
        if detect_pii(record.notes):
            if record.source_row_no is not None and record.source_row_no not in leak_rows:
                leak_rows.append(record.source_row_no)

    if leak_rows:
        status = "fail"
        summary = f"{len(leak_rows)} 条入库正文仍含未脱敏原值"
    elif pii_rows:
        status = "warn"
        summary = f"{len(pii_rows)} 条正文触发 PII，已脱敏入库"
    else:
        status = "pass"
        summary = "未触发正文 PII"

    return _check(
        "PII_IN_NOTES",
        status,
        summary,
        {
            "rows_with_pii": len(pii_rows),
            "detections": sum(len(r.pii_types) for r in pii_rows),
            "types": dict(type_counts),
            "stored_rows_scanned": len(stored),
            "leak_count": len(leak_rows),
        },
        {
            "rows": [
                {"row_no": r.source_row_no, "types": list(r.pii_types)} for r in pii_rows
            ],
            "leak_rows": sorted(leak_rows),
            "note": "只输出行号与类型，不输出任何原值；入库正文中的命中片段已替换为固定标记。",
        },
    )


# 6) 会员企业互动覆盖
def check_member_coverage(ctx: dict) -> dict:
    session = ctx["session"]
    as_of: date = ctx["as_of"]
    cutoff = as_of - timedelta(days=180)
    enterprises = list(
        session.scalars(
            select(MemberEnterprise)
            .where(
                MemberEnterprise.org_id == ctx["org_id"],
                MemberEnterprise.site_id == ctx["site_id"],
                MemberEnterprise.deleted_at.is_(None),
                MemberEnterprise.status == "active",
            )
            .order_by(MemberEnterprise.name)
        )
    )
    last_rows = session.execute(
        select(
            InteractionRecord.enterprise_id,
            sa.func.max(InteractionRecord.occurred_on),
        )
        .where(
            InteractionRecord.org_id == ctx["org_id"],
            InteractionRecord.site_id == ctx["site_id"],
            InteractionRecord.deleted_at.is_(None),
        )
        .group_by(InteractionRecord.enterprise_id)
    ).all()
    last_map = {enterprise_id: last_on for enterprise_id, last_on in last_rows}

    missing = []
    for enterprise in enterprises:
        last_on = last_map.get(enterprise.id)
        if last_on is None or last_on < cutoff:
            missing.append(
                {
                    "enterprise_id": str(enterprise.id),
                    "name": enterprise.name,
                    "last_interaction_on": _iso(last_on),
                    "days_since": (as_of - last_on).days if last_on else None,
                }
            )

    return _check(
        "MEMBER_COVERAGE",
        "info",
        f"active 会员 {len(enterprises)} 家，最近 180 天无互动 {len(missing)} 家（信息项，不判失败）",
        {
            "active_enterprises": len(enterprises),
            "covered": len(enterprises) - len(missing),
            "missing": len(missing),
        },
        {
            "as_of": as_of.isoformat(),
            "cutoff": cutoff.isoformat(),
            "items": missing,
            "note": "仅统计 status=active 的会员企业；本项为信息项，不参与成败判定。",
        },
    )


# 7) 自然键碰撞
def check_natural_key_collisions(ctx: dict) -> dict:
    duplicates = [r for r in ctx["rows"] if r.outcome == OUTCOME_DUPLICATE]
    grouped: dict[str, list[InteractionImportRow]] = defaultdict(list)
    for row in duplicates:
        if row.natural_key:
            grouped[row.natural_key].append(row)

    items = []
    for key, group in sorted(grouped.items(), key=lambda pair: min(r.source_row_no for r in pair[1])):
        group = sorted(group, key=lambda r: r.source_row_no)
        duplicate_nos = [r.source_row_no for r in group]
        first_row = min(
            [r.duplicate_of_row_no for r in group if r.duplicate_of_row_no is not None]
            or duplicate_nos
        )
        row_nos = sorted({first_row, *duplicate_nos})
        items.append(
            {
                "natural_key": short_key(key),
                "enterprise_name": group[0].raw_enterprise_name,
                "follow_up_date": group[0].raw_date,
                "method": group[0].raw_method,
                "row_nos": row_nos,
                "first_row_no": first_row,
                "duplicate_row_nos": duplicate_nos,
                "note": "同批次内自然键相同，后续行判为重复并跳过入库",
            }
        )
    status = "warn" if items else "pass"
    summary = (
        f"{len(items)} 组自然键碰撞，共 {len(duplicates)} 行判为重复"
        if items
        else "未发现自然键碰撞"
    )
    return _check(
        "NATURAL_KEY_COLLISION",
        status,
        summary,
        {"collision_groups": len(items), "duplicate_rows": len(duplicates)},
        {
            "items": items,
            "note": "自然键 = 企业 + 跟进人 + 日期 + 跟进方式；列出以便人工确认不是误判。",
        },
    )