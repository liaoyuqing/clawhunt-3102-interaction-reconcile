"""报告与对账单的名称展示：默认 raw（清洗后的企业名/姓名，需求要求清单含名称），masked 可切换。"""
from __future__ import annotations

import json

from openpyxl import load_workbook
from sqlalchemy import select

from app.models import InteractionImportRow
from app.reconcile import workbook
from app.reconcile.workbook import _mask_display_name


def _all_source_names(session, demo):
    rows = session.scalars(
        select(InteractionImportRow).where(
            InteractionImportRow.batch_id == demo["batch_id"]
        )
    ).all()
    return {row.raw_enterprise_name for row in rows} | {
        row.raw_follower_name for row in rows
    }


def test_default_reports_show_names(monkeypatch, session, demo):
    monkeypatch.setattr(workbook, "enterprise_name_display", "raw")
    orphan = next(
        check for check in demo["report"]["checks"] if check["code"] == "ORPHAN_INTERACTIONS"
    )
    expected = {"星海智造（苏州）有限公司", "蓝湾生物科技有限公司", "拓野新能源有限公司", "万象汇餐饮管理有限公司"}
    assert {item["enterprise_name"] for item in orphan["details"]["items"]} == expected
    assert all(item["follower_name"] for item in orphan["details"]["items"])
    text = json.dumps(demo["report"], ensure_ascii=False)
    for name in expected:
        assert name in text


def test_masked_mode_keeps_first_char_and_length(monkeypatch):
    monkeypatch.setattr(workbook, "enterprise_name_display", "masked")
    for name in ("瀚川精工", "星海智造（苏州）有限公司", "顾南"):
        masked = _mask_display_name(name)
        assert masked[0] == name[0]
        assert len(masked) == len(name)
        assert set(masked[1:]) <= {"*"}
    assert _mask_display_name("") == ""
    assert _mask_display_name(None) == ""


def test_names_with_pii_are_scrubbed_even_in_raw_mode(monkeypatch):
    monkeypatch.setattr(workbook, "enterprise_name_display", "raw")
    scrubbed = _mask_display_name("13800138000 工作室")
    assert "13800138000" not in scrubbed
    assert _mask_display_name("user@example.com 供应链") == "[邮箱] 供应链"


def test_workbook_sheet_contains_names(monkeypatch, session, demo):
    monkeypatch.setattr(workbook, "enterprise_name_display", "raw")
    book = load_workbook(demo["xlsx_path"], read_only=True)
    joined = " ".join(
        str(cell.value)
        for sheet in book.worksheets
        for row in sheet.iter_rows()
        for cell in row
        if cell.value is not None
    )
    book.close()
    orphan_names = {item["enterprise_name"] for item in next(
        check for check in demo["report"]["checks"] if check["code"] == "ORPHAN_INTERACTIONS"
    )["details"]["items"]}
    assert orphan_names
    for name in orphan_names:
        assert name in joined


def test_masked_mode_hides_names_in_workbook(monkeypatch, tmp_path, session, demo):
    monkeypatch.setattr(workbook, "enterprise_name_display", "masked")
    path = tmp_path / "masked.xlsx"
    workbook.write_reconciliation_workbook(demo["report"], path)
    book = load_workbook(path, read_only=True)
    joined = " ".join(
        str(cell.value)
        for sheet in book.worksheets
        for row in sheet.iter_rows()
        for cell in row
        if cell.value is not None
    )
    book.close()
    for name in _all_source_names(session, demo):
        assert name not in joined
    assert "*" in joined
