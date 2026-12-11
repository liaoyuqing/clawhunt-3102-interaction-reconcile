"""报告与对账单的企业名/姓名脱敏展示：默认 masked，原名仅留在库内。"""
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


def test_display_name_keeps_first_char_and_length():
    for name in ("瀚川精工", "星海智造（苏州）有限公司", "顾南"):
        masked = _mask_display_name(name)
        assert masked[0] == name[0]
        assert len(masked) == len(name)
        assert set(masked[1:]) <= {"*"}
    assert _mask_display_name("") == ""
    assert _mask_display_name(None) == ""


def test_report_json_hides_full_names(session, demo):
    names = _all_source_names(session, demo)
    assert names
    text = json.dumps(demo["report"], ensure_ascii=False)
    for name in names:
        assert name not in text
    orphan = next(
        check for check in demo["report"]["checks"] if check["code"] == "ORPHAN_INTERACTIONS"
    )
    assert all(item["enterprise_name"].endswith("*") for item in orphan["details"]["items"])
    assert all(item["follower_name"].endswith("*") for item in orphan["details"]["items"])


def test_workbook_hides_full_names(session, demo):
    names = _all_source_names(session, demo)
    book = load_workbook(demo["xlsx_path"], read_only=True)
    joined = " ".join(
        str(cell.value)
        for sheet in book.worksheets
        for row in sheet.iter_rows()
        for cell in row
        if cell.value is not None
    )
    book.close()
    for name in names:
        assert name not in joined
    assert "*" in joined


def test_raw_mode_returns_original(monkeypatch):
    monkeypatch.setattr(workbook, "enterprise_name_display", "raw")
    assert _mask_display_name("瀚川精工") == "瀚川精工"
