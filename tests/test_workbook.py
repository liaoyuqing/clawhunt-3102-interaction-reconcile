"""对账单 xlsx 的页签、矩阵与清单内容抽查。"""
from __future__ import annotations

from openpyxl import load_workbook


def _rows(path, name):
    workbook = load_workbook(path, read_only=True)
    sheet = workbook[name]
    values = [[cell.value for cell in row] for row in sheet.iter_rows()]
    workbook.close()
    return values


def test_matrix_sheet_has_months_and_three_blocks(demo):
    values = _rows(demo["xlsx_path"], "跟进方式×月份矩阵")
    flat = [value for row in values for value in row if value is not None]
    for month in ("2025-09", "2025-10", "2025-11", "2025-12", "2026-01", "2026-02"):
        assert month in flat
    for method in ("拜访", "电话", "微信", "邮件", "活动"):
        assert method in flat
    for block in (
        "一、源文件计数",
        "二、入库结果计数",
        "三、逐格差异（入库 − 源文件，全 0 即一致）",
    ):
        assert block in flat
    assert 41 in flat
    assert 0 in flat


def test_orphan_sheet_lists_four_rows(demo):
    values = _rows(demo["xlsx_path"], "孤儿互动")
    row_nos = {row[0] for row in values if isinstance(row[0], int)}
    assert row_nos == {6, 19, 33, 45}
    from app.reconcile.workbook import _mask_display_name

    names = {row[1] for row in values if row[1]}
    assert _mask_display_name("星海智造（苏州）有限公司") in names
    assert _mask_display_name("万象汇餐饮管理有限公司") in names
    assert "星海智造（苏州）有限公司" not in names


def test_workbook_has_exactly_five_named_sheets(demo):
    """需求写明 5 个页签：汇总、矩阵、孤儿、跟进人未匹配、自然键碰撞。"""
    workbook = load_workbook(demo["xlsx_path"], read_only=True)
    assert workbook.sheetnames == [
        "汇总",
        "跟进方式×月份矩阵",
        "孤儿互动",
        "跟进人未匹配",
        "自然键碰撞",
    ]
    workbook.close()


def test_list_sheets_mask_pii_shaped_names(demo):
    """孤儿/未匹配/碰撞三类清单同样过脱敏：企业名或姓名里夹带 PII 时不得原样落盘。"""
    from app.pii import scrub_text

    for sheet in ("孤儿互动", "跟进人未匹配", "自然键碰撞"):
        joined = " ".join(
            str(value) for row in _rows(demo["xlsx_path"], sheet) for value in row if value
        )
        for raw in ("13900000001", "6222020000000000019", "110101199001010011"):
            assert raw not in joined, sheet
        # 清单里的每个名字都必须已过脱敏：再扫一遍不应命中四类 PII
        assert scrub_text(joined)[1] == [], sheet


def test_mask_name_scrubs_legacy_fifteen_digit_id():
    """15 位旧身份证（1999 年前签发）同样是 PII，必须整段替换。"""
    from app.reconcile.workbook import _mask_name

    masked = _mask_name("天工机械 110101900101001 王工")
    assert "110101900101001" not in masked
    assert "[身份证号]" in masked


def test_mask_name_scrubs_pii_inside_name():
    """企业名/姓名里夹带手机号、证件号时，写进对账单前必须整段替换。"""
    from app.reconcile.workbook import _mask_name

    masked = _mask_name("星河科技 13900000001 联系人")
    assert "13900000001" not in masked
    assert "[手机号]" in masked
    assert _mask_name("普通企业名") == "普通企业名"


def test_collision_sheet_has_no_hash_and_no_raw_name(demo):
    """对账单不落哈希前 12 位，也不落未脱敏的企业名。"""
    values = _rows(demo["xlsx_path"], "自然键碰撞")
    joined = " ".join(str(value) for row in values for value in row if value)
    import re

    assert re.search(r"[0-9a-f]{12}", joined) is None
    header = [value for value in values[3] if value]
    assert "碰撞组" in header
    # 表头写实际内容：企业名按需求保留，只把夹带的 PII 片段替换掉
    assert "企业名" in header
    assert "已脱敏" not in "".join(str(value) for value in header)


def test_unmatched_and_collision_sheets(demo):
    values = _rows(demo["xlsx_path"], "跟进人未匹配")
    from app.reconcile.workbook import _mask_display_name

    names = {row[0] for row in values if isinstance(row[1], int)}
    assert names == {_mask_display_name(name) for name in ("顾南", "陆晨", "白露")}
    collision_values = _rows(demo["xlsx_path"], "自然键碰撞")
    joined = " ".join(str(value) for row in collision_values for value in row if value)
    assert "14" in joined and "30" in joined and "47" in joined


def test_workbook_properties(demo):
    workbook = load_workbook(demo["xlsx_path"], read_only=True)
    assert workbook.properties.title == "互动记录对账单（虚构样例）"
    assert workbook.properties.creator == "S2-IMP-026 interaction reconcile"
    workbook.close()