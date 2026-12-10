"""AC1：跟进方式 × 月份矩阵逐格比对，源文件与入库必须完全一致。"""
from __future__ import annotations

import csv
from collections import Counter
from datetime import date

from sqlalchemy import select

from app.config import DEFAULT_ORG_ID, DEFAULT_SITE_ID
from app.mappers.interaction_record_mapper import InteractionRecordMapper
from app.mappers.source_rows import read_source_file
from app.models import InteractionRecord
from app.normalize import month_key, normalize_methods, normalize_name, parse_follow_up_date
from app.services.pipeline import SAMPLE_DIR
from tests.helpers import check


def _reference_members() -> set[str]:
    with (SAMPLE_DIR / "members.csv").open(encoding="utf-8-sig", newline="") as handle:
        return {
            normalize_name(row["name"])
            for row in csv.DictReader(handle)
            if row.get("status", "active") == "active"
        }


def _reference_followers() -> set[str]:
    with (SAMPLE_DIR / "followers.csv").open(encoding="utf-8-sig", newline="") as handle:
        return {normalize_name(row["name"]) for row in csv.DictReader(handle)}


def _expected_matrix() -> Counter[tuple[str, str]]:
    """完全从源 CSV 独立重算矩阵，不读取导入结果。"""
    rows, _text, _sha = read_source_file(SAMPLE_DIR / "interactions_source.csv")
    members = _reference_members()
    followers = _reference_followers()
    seen: set[tuple[str, str, date, str]] = set()
    counter: Counter[tuple[str, str]] = Counter()
    for row in rows:
        if not (row.enterprise_name and row.follower_name and row.method_raw and row.date_raw):
            continue
        parsed = parse_follow_up_date(row.date_raw)
        methods, unknown = normalize_methods(row.method_raw)
        if parsed is None or unknown or not methods:
            continue
        enterprise = normalize_name(row.enterprise_name)
        follower = normalize_name(row.follower_name)
        if enterprise not in members or follower not in followers:
            continue
        if any((enterprise, follower, parsed, method) in seen for method in methods):
            continue
        for method in methods:
            seen.add((enterprise, follower, parsed, method))
            counter[(method, month_key(parsed))] += 1
    return counter


def test_matrix_every_cell_matches(demo):
    matrix = check(demo["report"], "FOLLOWUP_METHOD_MONTH_MATRIX")
    assert matrix["status"] == "pass"
    assert matrix["metrics"]["cells"] == 30
    assert matrix["metrics"]["mismatched_cells"] == 0
    assert matrix["metrics"]["source_total"] == 41
    assert matrix["metrics"]["database_total"] == 41
    assert matrix["details"]["drift"] == []
    for method in matrix["details"]["methods"]:
        for month, cell in method["cells"].items():
            assert cell["source"] == cell["database"], (method["method"], month)


def test_matrix_matches_independent_recount(demo):
    expected = _expected_matrix()
    matrix = check(demo["report"], "FOLLOWUP_METHOD_MONTH_MATRIX")
    months = matrix["details"]["months"]
    assert set(months) == {"2025-09", "2025-10", "2025-11", "2025-12", "2026-01", "2026-02"}
    actual = {
        (method["method"], month): cell["source"]
        for method in matrix["details"]["methods"]
        for month, cell in method["cells"].items()
    }
    assert {key: value for key, value in actual.items() if value} == dict(expected)


def test_matrix_includes_split_records(demo):
    matrix = check(demo["report"], "FOLLOWUP_METHOD_MONTH_MATRIX")
    counts = demo["report"]["counts"]
    assert counts["split_extra"] == 6
    assert matrix["metrics"]["records_checked"] == 41
    assert matrix["metrics"]["records_checked"] == (
        counts["created_records"] + counts["updated_records"] + counts["unchanged_records"]
    )


def test_matrix_detects_database_drift(session, demo):
    record = session.scalars(
        select(InteractionRecord).order_by(InteractionRecord.natural_key)
    ).first()
    record.occurred_month = "2099-01"
    session.flush()
    mapper = InteractionRecordMapper(
        session,
        org_id=DEFAULT_ORG_ID,
        site_id=DEFAULT_SITE_ID,
        as_of=date(2026, 3, 1),
    )
    report = mapper.reconcile(demo["batch_id"], as_of=date(2026, 3, 1))
    matrix = check(report, "FOLLOWUP_METHOD_MONTH_MATRIX")
    assert matrix["status"] == "fail"
    assert matrix["metrics"]["mismatched_cells"] >= 1
    drifted_months = {item["month"] for item in matrix["details"]["drift"]}
    assert "2099-01" in drifted_months


def test_matrix_detects_method_drift(session, demo):
    record = session.scalars(
        select(InteractionRecord).order_by(InteractionRecord.natural_key)
    ).first()
    record.follow_up_method = "event" if record.follow_up_method != "event" else "call"
    session.flush()
    mapper = InteractionRecordMapper(
        session,
        org_id=DEFAULT_ORG_ID,
        site_id=DEFAULT_SITE_ID,
        as_of=date(2026, 3, 1),
    )
    report = mapper.reconcile(demo["batch_id"], as_of=date(2026, 3, 1))
    matrix = check(report, "FOLLOWUP_METHOD_MONTH_MATRIX")
    assert matrix["status"] == "fail"
    assert matrix["metrics"]["mismatched_cells"] >= 1
