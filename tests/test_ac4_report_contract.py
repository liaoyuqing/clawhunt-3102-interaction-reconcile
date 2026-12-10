"""AC4：7 个检查项必须全部出现在报告中，且报告/对账单结构完整。"""
from __future__ import annotations

import json
from pathlib import Path

from openpyxl import load_workbook

from app.reconcile.checks import CHECK_CODES, CHECK_TITLES


def test_all_seven_checks_present_in_order(demo):
    report = demo["report"]
    assert report["check_count"] == 7
    assert report["check_codes"] == CHECK_CODES
    assert [item["code"] for item in report["checks"]] == CHECK_CODES
    assert [item["order"] for item in report["checks"]] == list(range(1, 8))
    for item in report["checks"]:
        assert item["title"] == CHECK_TITLES[item["code"]]
        assert item["status"] in {"pass", "warn", "fail", "info"}
        assert isinstance(item["metrics"], dict)
        assert item["summary"]


def test_report_json_file_matches_returned_report(demo):
    path = Path(demo["report_path"])
    assert path.exists()
    loaded = json.loads(path.read_text(encoding="utf-8"))
    assert loaded["batch_id"] == demo["report"]["batch_id"]
    assert loaded["check_codes"] == demo["report"]["check_codes"]
    assert loaded["overall_status"] == "warn"


def test_workbook_has_five_expected_sheets(demo):
    workbook = load_workbook(demo["xlsx_path"], read_only=True)
    assert workbook.sheetnames == [
        "汇总",
        "跟进方式×月份矩阵",
        "孤儿互动",
        "跟进人未匹配",
        "自然键碰撞",
    ]
    workbook.close()


def test_all_checks_visible_on_summary_sheet(demo):
    workbook = load_workbook(demo["xlsx_path"], read_only=True)
    summary = workbook["汇总"]
    values = {
        str(cell.value)
        for row in summary.iter_rows()
        for cell in row
        if cell.value is not None
    }
    for code in CHECK_CODES:
        assert code in values, code
    workbook.close()


def test_overall_status_precedence(demo):
    report = demo["report"]
    statuses = [item["status"] for item in report["checks"]]
    assert "fail" not in statuses
    assert report["overall_status"] == "warn"
    assert sum(1 for status in statuses if status == "warn") == 4
    assert sum(1 for status in statuses if status == "info") == 1
