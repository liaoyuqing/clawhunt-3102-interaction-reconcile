"""AC2：预埋的 4 条孤儿互动必须全部出现在对账单孤儿清单中。"""
from __future__ import annotations

from sqlalchemy import func, select

from app.models import InteractionImportRow, InteractionRecord, MemberEnterprise
from app.reconcile.workbook import _mask_display_name
from tests.helpers import check

_RAW_NAMES = {
    6: "星海智造（苏州）有限公司",
    19: "蓝湾生物科技有限公司",
    33: "拓野新能源有限公司",
    45: "万象汇餐饮管理有限公司",
}

EXPECTED = [
    {"row_no": 6, "enterprise_name": _mask_display_name(_RAW_NAMES[6]), "follow_up_date": "2025-10-14"},
    {"row_no": 19, "enterprise_name": _mask_display_name(_RAW_NAMES[19]), "follow_up_date": "2025-12-03"},
    {"row_no": 33, "enterprise_name": _mask_display_name(_RAW_NAMES[33]), "follow_up_date": "2026-01-21"},
    {"row_no": 45, "enterprise_name": _mask_display_name(_RAW_NAMES[45]), "follow_up_date": "2026-02-09"},
]


def test_all_four_embedded_orphans_are_listed(session, demo):
    orphans = check(demo["report"], "ORPHAN_INTERACTIONS")
    assert orphans["status"] == "warn"
    items = orphans["details"]["items"]
    assert [item["row_no"] for item in items] == [6, 19, 33, 45]
    assert orphans["metrics"]["orphan_count"] == 4
    for expected, item in zip(EXPECTED, items):
        assert item["row_no"] == expected["row_no"]
        assert item["enterprise_name"] == expected["enterprise_name"]
        assert item["enterprise_name"].endswith("*")
        assert _RAW_NAMES[expected["row_no"]] not in item["enterprise_name"]
        assert item["follow_up_date"] == expected["follow_up_date"]
        assert item["follower_name"]
        assert item["reason"]
        assert item["follower_name"].endswith("*")
    raw_stored = {
        row.raw_enterprise_name
        for row in session.scalars(
            select(InteractionImportRow).where(
                InteractionImportRow.batch_id == demo["batch_id"]
            )
        )
        if row.source_row_no in _RAW_NAMES
    }
    assert raw_stored == set(_RAW_NAMES.values())


def test_orphan_rows_never_persisted(session, demo):
    assert demo["report"]["counts"]["error_rows"] == 10
    count = session.scalar(
        select(func.count(InteractionRecord.id)).where(
            InteractionRecord.source_batch_id == demo["batch_id"],
            InteractionRecord.source_row_no.in_([6, 19, 33, 45]),
        )
    )
    assert count == 0


def test_orphan_names_absent_from_member_master(session):
    names = set(_RAW_NAMES.values())
    stored = set(session.scalars(select(MemberEnterprise.name)))
    assert names.isdisjoint(stored)
