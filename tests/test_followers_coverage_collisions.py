"""其余检查项：跟进人未匹配、会员覆盖（信息项）、自然键碰撞。"""
from __future__ import annotations

from datetime import date, timedelta

import sqlalchemy as sa

from app.mappers.interaction_record_mapper import InteractionRecordMapper
from app.models import InteractionRecord
from app.reconcile.workbook import _mask_display_name
from tests.helpers import check


def test_unmatched_followers_grouped_by_raw_name(demo):
    unmatched = check(demo["report"], "UNMATCHED_FOLLOWERS")
    assert unmatched["status"] == "warn"
    items = {item["follower_name"]: item for item in unmatched["details"]["items"]}
    gu, lu, bai = (_mask_display_name(name) for name in ("顾南", "陆晨", "白露"))
    assert set(items) == {gu, lu, bai}
    assert all(name.endswith("*") for name in items)
    assert items[gu]["count"] == 2
    assert items[gu]["row_nos"] == [12, 21]
    assert items[lu]["count"] == 1
    assert items[lu]["row_nos"] == [27]
    assert items[bai]["count"] == 1
    assert items[bai]["row_nos"] == [40]
    assert unmatched["metrics"] == {"unmatched_names": 3, "unmatched_rows": 4}


def test_member_coverage_is_informational_only(demo):
    coverage = check(demo["report"], "MEMBER_COVERAGE")
    assert coverage["status"] == "info"
    assert coverage["metrics"]["active_enterprises"] == 17
    assert coverage["metrics"]["missing"] == 3
    names = {item["name"] for item in coverage["details"]["items"]}
    assert names == {
        _mask_display_name(name) for name in ("沐阳新材", "合川物流", "阅山文化")
    }
    assert _mask_display_name("远山食品") not in names
    assert all(name.endswith("*") for name in names)
    cutoff = (date(2026, 3, 1) - timedelta(days=180)).isoformat()
    assert coverage["details"]["cutoff"] == cutoff


def test_member_coverage_stays_info_when_everything_missing(session, demo):
    session.execute(sa.delete(InteractionRecord))
    session.flush()
    mapper = InteractionRecordMapper(
        session,
        org_id=demo["org_id"],
        site_id=demo["site_id"],
        as_of=date(2026, 3, 1),
    )
    report = mapper.reconcile(demo["batch_id"])
    coverage = check(report, "MEMBER_COVERAGE")
    assert coverage["status"] == "info"
    assert coverage["metrics"]["missing"] == 17
    assert report["overall_status"] == "fail"


def test_natural_key_collisions_listed(demo):
    collision = check(demo["report"], "NATURAL_KEY_COLLISION")
    assert collision["status"] == "warn"
    assert collision["metrics"] == {"collision_groups": 3, "duplicate_rows": 3}
    groups = {tuple(item["row_nos"]): item for item in collision["details"]["items"]}
    assert set(groups) == {(9, 14), (24, 30), (41, 47)}
    assert groups[(9, 14)]["first_row_no"] == 9
    assert groups[(24, 30)]["first_row_no"] == 24
    assert groups[(41, 47)]["first_row_no"] == 41
    for item in collision["details"]["items"]:
        assert item["enterprise_name"]
        assert item["follow_up_date"]
        assert item["method"]
        assert item["natural_key"]
