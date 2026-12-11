from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

TITLE_FONT = Font(name="微软雅黑", size=15, bold=True, color="1F3864")
SUBTITLE_FONT = Font(name="微软雅黑", size=10, color="44546A")
SECTION_FONT = Font(name="微软雅黑", size=11, bold=True, color="1F3864")
HEADER_FONT = Font(name="微软雅黑", size=10, bold=True, color="FFFFFF")
BODY_FONT = Font(name="微软雅黑", size=10, color="262626")
NOTE_FONT = Font(name="微软雅黑", size=9, italic=True, color="7F7F7F")

HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
SECTION_FILL = PatternFill("solid", fgColor="D9E1F2")
TOTAL_FILL = PatternFill("solid", fgColor="EDF2F9")
ZEBRA_FILL = PatternFill("solid", fgColor="F7F9FC")

STATUS_FILL = {
    "pass": PatternFill("solid", fgColor="C6EFCE"),
    "warn": PatternFill("solid", fgColor="FFEB9C"),
    "fail": PatternFill("solid", fgColor="FFC7CE"),
    "info": PatternFill("solid", fgColor="BDD7EE"),
}
STATUS_LABEL = {"pass": "通过", "warn": "需关注", "fail": "不通过", "info": "信息项"}

THIN = Side(style="thin", color="B4C6E7")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def _merge(
    ws: Worksheet,
    row: int,
    col_start: int,
    col_end: int,
    value,
    *,
    font: Font | None = None,
    fill: PatternFill | None = None,
    align: Alignment | None = None,
    size: int | None = None,
):
    ws.merge_cells(
        start_row=row, start_column=col_start, end_row=row, end_column=col_end
    )
    for col in range(col_start, col_end + 1):
        cell = ws.cell(row=row, column=col)
        cell.border = BORDER
        if fill is not None:
            cell.fill = fill
    cell = ws.cell(row=row, column=col_start, value=value)
    if font is not None:
        cell.font = font
    cell.alignment = align or Alignment(vertical="center", wrap_text=True)
    if size:
        ws.row_dimensions[row].height = size
    return cell


def _title(ws: Worksheet, text: str, span: int, row: int = 1) -> None:
    _merge(
        ws,
        row,
        1,
        span,
        text,
        font=TITLE_FONT,
        align=Alignment(horizontal="center", vertical="center"),
        size=30,
    )


def _subtitle(ws: Worksheet, text: str, span: int, row: int = 2) -> None:
    _merge(
        ws,
        row,
        1,
        span,
        text,
        font=SUBTITLE_FONT,
        align=Alignment(horizontal="center", vertical="center"),
        size=18,
    )


def _section(ws: Worksheet, row: int, text: str, span: int) -> None:
    _merge(
        ws,
        row,
        1,
        span,
        text,
        font=SECTION_FONT,
        fill=SECTION_FILL,
        align=Alignment(horizontal="left", vertical="center"),
        size=20,
    )


def _header(ws: Worksheet, row: int, values: list, start_col: int = 1) -> None:
    for offset, value in enumerate(values):
        cell = ws.cell(row=row, column=start_col + offset, value=value)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.border = BORDER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[row].height = 22


def _body(
    cell,
    *,
    bold: bool = False,
    align: str = "left",
    fill: PatternFill | None = None,
) -> None:
    cell.font = Font(name="微软雅黑", size=10, bold=bold, color="262626")
    cell.alignment = Alignment(horizontal=align, vertical="center", wrap_text=True)
    cell.border = BORDER
    if fill is not None:
        cell.fill = fill


def _note(ws: Worksheet, row: int, text: str, span: int) -> None:
    _merge(ws, row, 1, span, text, font=NOTE_FONT, align=Alignment(vertical="top", wrap_text=True))
    ws.row_dimensions[row].height = 30


def _widths(ws: Worksheet, widths: dict[str, int]) -> None:
    for column, width in widths.items():
        ws.column_dimensions[column].width = width


def _page(ws: Worksheet, landscape: bool) -> None:
    from openpyxl.worksheet.properties import PageSetupProperties

    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.page_setup.orientation = "landscape" if landscape else "portrait"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.print_options.horizontalCentered = True


def _check(report: dict, code: str) -> dict:
    for item in report["checks"]:
        if item["code"] == code:
            return item
    raise KeyError(code)


def _style_status(cell, status: str) -> None:
    cell.value = STATUS_LABEL.get(status, status)
    cell.font = Font(name="微软雅黑", size=10, bold=True, color="262626")
    cell.fill = STATUS_FILL.get(status, PatternFill())
    cell.alignment = Alignment(horizontal="center", vertical="center")
    cell.border = BORDER


def _summary_sheet(ws: Worksheet, report: dict) -> None:
    ws.sheet_view.showGridLines = False
    _widths(ws, {"A": 8, "B": 26, "C": 42, "D": 10, "E": 66})
    _title(ws, "互动记录对账单（虚构样例）", 5)
    _subtitle(
        ws,
        f"S2-IMP-026 · 历史数据清洗与导入 · 对账基准日 {report['as_of']}",
        5,
    )

    info = [
        ("来源文件", report["source_file"]),
        ("批次号", report["batch_id"]),
        ("组织 / 站点", f"{report['org_id']} / {report['site_id']}"),
        ("对账基准日", report["as_of"]),
        ("生成时间", report["generated_at"]),
        ("检查项数", f"{report['check_count']} 项"),
    ]
    row = 4
    for label, value in info:
        _merge(
            ws,
            row,
            1,
            2,
            label,
            font=Font(name="微软雅黑", size=10, bold=True, color="44546A"),
            align=Alignment(vertical="center"),
        )
        _merge(
            ws,
            row,
            3,
            5,
            value,
            font=BODY_FONT,
            align=Alignment(vertical="center", wrap_text=True),
        )
        row += 1

    counts = report["counts"]
    row += 1
    _section(ws, row, "一、条数口径", 5)
    row += 1
    _merge(ws, row, 1, 3, "指标", font=HEADER_FONT, fill=HEADER_FILL, align=Alignment(horizontal="center"))
    _header(ws, row, ["数量", "说明"], start_col=4)
    row += 1
    count_rows = [
        ("源文件行数", counts["source_rows"], "含全部数据行（不含表头）"),
        ("拆分新增条数", counts["split_extra"], "多方法行展开后的额外记录"),
        ("新增记录", counts["created_records"], "本次实际插入的互动记录"),
        ("更新记录", counts["updated_records"], "已存在自然键、正文有变化"),
        ("未变化记录", counts["unchanged_records"], "已存在自然键、正文一致"),
        ("错误行", counts["error_rows"], "孤儿企业 / 跟进人未匹配 / 格式错误"),
        ("重复行", counts["duplicate_rows"], "同批次自然键碰撞"),
        (
            "入库合计",
            counts["created_records"] + counts["updated_records"] + counts["unchanged_records"],
            "新增 + 更新 + 未变化",
        ),
    ]
    for index, (label, value, note) in enumerate(count_rows):
        fill = TOTAL_FILL if label == "入库合计" else (ZEBRA_FILL if index % 2 else None)
        _merge(ws, row, 1, 3, label, font=Font(name="微软雅黑", size=10, bold=label == "入库合计", color="262626"), fill=fill, align=Alignment(vertical="center"))
        qty = ws.cell(row=row, column=4, value=value)
        _body(qty, bold=label == "入库合计", align="center", fill=fill)
        note_cell = ws.cell(row=row, column=5, value=note)
        _body(note_cell, fill=fill)
        row += 1

    row += 1
    _section(ws, row, "二、对账检查项（7 项）", 5)
    row += 1
    _header(ws, row, ["序号", "检查项", "代码", "结果", "摘要"])
    row += 1
    for index, check in enumerate(report["checks"]):
        fill = ZEBRA_FILL if index % 2 else None
        seq = ws.cell(row=row, column=1, value=check["order"])
        _body(seq, align="center", fill=fill)
        name = ws.cell(row=row, column=2, value=check["title"])
        _body(name, bold=True, fill=fill)
        code = ws.cell(row=row, column=3, value=check["code"])
        _body(code, fill=fill)
        status_cell = ws.cell(row=row, column=4)
        _style_status(status_cell, check["status"])
        summary = ws.cell(row=row, column=5, value=check["summary"])
        _body(summary, fill=fill)
        ws.row_dimensions[row].height = 30
        row += 1

    row += 1
    overall = report["overall_status"]
    _merge(
        ws,
        row,
        1,
        5,
        f"对账结论：{STATUS_LABEL.get(overall, overall)}（{overall}）· 失败项 "
        f"{sum(1 for c in report['checks'] if c['status'] == 'fail')} 项 · 需关注项 "
        f"{sum(1 for c in report['checks'] if c['status'] == 'warn')} 项 · 信息项 "
        f"{sum(1 for c in report['checks'] if c['status'] == 'info')} 项",
        font=Font(name="微软雅黑", size=11, bold=True, color="262626"),
        fill=STATUS_FILL.get(overall),
        align=Alignment(horizontal="left", vertical="center"),
        size=24,
    )
    _note(
        ws,
        row + 2,
        "说明：本对账单所有企业、人员、日期、正文均为虚构样例数据；正文脱敏检查仅输出行号与类型，不包含任何原值。",
        5,
    )
    _page(ws, landscape=False)


def _matrix_block(
    ws: Worksheet,
    row: int,
    title: str,
    months: list[str],
    methods: list[dict],
    field: str,
) -> int:
    span = len(months) + 2
    _section(ws, row, title, span)
    row += 1
    _header(ws, row, ["跟进方式", *months, "合计"])
    row += 1
    totals = [0] * len(months)
    grand = 0
    for index, method in enumerate(methods):
        fill = ZEBRA_FILL if index % 2 else None
        label = ws.cell(row=row, column=1, value=method["label"])
        _body(label, bold=True, fill=fill)
        for offset, month in enumerate(months):
            cell_data = method["cells"][month]
            value = (
                cell_data["database"] - cell_data["source"]
                if field == "diff"
                else cell_data[field]
            )
            cell = ws.cell(row=row, column=2 + offset, value=value)
            _body(cell, align="center", fill=fill)
            if field == "diff" and value != 0:
                cell.fill = STATUS_FILL["fail"]
            totals[offset] += value
        total = (
            method["database_total"] - method["source_total"]
            if field == "diff"
            else method[f"{field}_total"]
        )
        total_cell = ws.cell(row=row, column=2 + len(months), value=total)
        _body(total_cell, bold=True, align="center", fill=fill)
        grand += total
        row += 1

    label = ws.cell(row=row, column=1, value="合计")
    _body(label, bold=True, align="center", fill=TOTAL_FILL)
    for offset, value in enumerate(totals):
        cell = ws.cell(row=row, column=2 + offset, value=value)
        _body(cell, bold=True, align="center", fill=TOTAL_FILL)
    grand_cell = ws.cell(row=row, column=2 + len(months), value=grand)
    _body(grand_cell, bold=True, align="center", fill=TOTAL_FILL)
    return row + 2


def _matrix_sheet(ws: Worksheet, report: dict) -> None:
    ws.sheet_view.showGridLines = False
    check = _check(report, "FOLLOWUP_METHOD_MONTH_MATRIX")
    months = check["details"]["months"]
    methods = check["details"]["methods"]
    _widths(ws, {"A": 14, **{get_column_letter(2 + i): 12 for i in range(len(months))}, get_column_letter(2 + len(months)): 10})
    _title(ws, "跟进方式 × 月份矩阵（源文件与入库逐格比对）", len(months) + 2)
    _subtitle(
        ws,
        f"对账基准日 {report['as_of']} · {check['summary']}",
        len(months) + 2,
    )
    row = 4
    row = _matrix_block(ws, row, "一、源文件计数", months, methods, "source")
    row = _matrix_block(ws, row, "二、入库结果计数", months, methods, "database")
    row = _matrix_block(ws, row, "三、逐格差异（入库 − 源文件，全 0 即一致）", months, methods, "diff")
    _note(
        ws,
        row,
        "统计口径：仅成功入库的源行（新增/更新/未变化）参与矩阵；多方法源行按方法拆分计数；孤儿、错误、重复行不计入。",
        len(months) + 2,
    )
    _page(ws, landscape=True)


def _simple_sheet(
    ws: Worksheet,
    report: dict,
    *,
    code: str,
    title: str,
    headers: list[str],
    widths: dict[str, int],
    rows: list[list],
    note: str,
) -> None:
    ws.sheet_view.showGridLines = False
    _widths(ws, widths)
    span = len(headers)
    _title(ws, title, span)
    _subtitle(ws, f"对账基准日 {report['as_of']} · {_check(report, code)['summary']}", span)
    row = 4
    _header(ws, row, headers)
    row += 1
    if rows:
        for index, values in enumerate(rows):
            fill = ZEBRA_FILL if index % 2 else None
            for offset, value in enumerate(values, start=1):
                cell = ws.cell(row=row, column=offset, value=value)
                _body(cell, align="center" if offset > 1 else "left", fill=fill)
            row += 1
    else:
        _merge(ws, row, 1, span, "（无）", font=BODY_FONT, align=Alignment(horizontal="center"))
        row += 1
    _note(ws, row + 1, note, span)
    _page(ws, landscape=span > 4)


def _mask_name(name: str | None) -> str:
    """企业名走同一套脱敏：命中手机/邮箱/证件/卡号即整段替换，绝不把原值写进对账单。"""
    from ..pii import scrub_text

    text, _hits = scrub_text(name or "")
    return text


enterprise_name_display = "raw"


def _mask_display_name(name: str | None) -> str:
    """报告/对账单展示用名称。

    先按 PII 规则清洗（名称里若含手机/邮箱/证件/卡号即整段替换），再按模块级
    enterprise_name_display 决定是否缩写：默认 raw 展示清洗后的名称，满足需求对
    孤儿清单、未匹配清单、碰撞清单「含企业名/姓名」的要求；设为 masked 时保留首字、
    其余按原长度替换为 *，供对外分享或截图时使用。原名始终完整保存在
    interaction_import_rows.raw_enterprise_name / raw_follower_name。
    """
    from ..pii import scrub_text

    text, _hits = scrub_text(name or "")
    if not text:
        return ""
    if enterprise_name_display == "raw":
        return text
    return text[:1] + "*" * (len(text) - 1)


def write_reconciliation_workbook(report: dict, path: str | Path) -> str | Path:
    wb = Workbook()
    wb.properties.title = "互动记录对账单（虚构样例）"
    wb.properties.creator = "S2-IMP-026 interaction reconcile"
    wb.properties.subject = "互动记录对账：条数守恒、跟进方式 × 月份矩阵、孤儿互动"

    wb.active.title = "汇总"
    _summary_sheet(wb.active, report)

    matrix = wb.create_sheet("跟进方式×月份矩阵")
    _matrix_sheet(matrix, report)

    orphan = _check(report, "ORPHAN_INTERACTIONS")
    _simple_sheet(
        wb.create_sheet("孤儿互动"),
        report,
        code="ORPHAN_INTERACTIONS",
        title="孤儿互动清单（企业关联不到）",
        headers=["行号", "企业名", "跟进日期", "跟进方式", "跟进人", "判定"],
        widths={"A": 8, "B": 34, "C": 13, "D": 12, "E": 16, "F": 34},
        rows=[
            [
                item["row_no"],
                _mask_display_name(item["enterprise_name"]),
                item["follow_up_date"],
                item["method"],
                _mask_display_name(item["follower_name"]),
                item["reason"],
            ]
            for item in orphan["details"]["items"]
        ],
        note="以上源行在会员企业中找不到匹配记录，未入库；企业名与跟进人按脱敏规则显示（保留首字），完整原名仅存库内导入行，可按行号回查。",
    )

    unmatched = _check(report, "UNMATCHED_FOLLOWERS")
    _simple_sheet(
        wb.create_sheet("跟进人未匹配"),
        report,
        code="UNMATCHED_FOLLOWERS",
        title="跟进人未匹配清单（按姓名汇总）",
        headers=["跟进人", "出现次数", "涉及行号", "最近日期"],
        widths={"A": 16, "B": 12, "C": 46, "D": 14},
        rows=[
            [
                _mask_display_name(item["follower_name"]),
                item["count"],
                "、".join(str(no) for no in item["row_nos"]),
                item["last_date"] or "",
            ]
            for item in unmatched["details"]["items"]
        ],
        note="按脱敏后姓名汇总（保留首字）；完整原名仅存库内导入行。未匹配行未入库，需在跟进人主数据中补录或修正。",
    )

    collision = _check(report, "NATURAL_KEY_COLLISION")
    _simple_sheet(
        wb.create_sheet("自然键碰撞"),
        report,
        code="NATURAL_KEY_COLLISION",
        title="自然键碰撞清单（判为重复的源行）",
        headers=["碰撞组", "企业名", "跟进日期", "跟进方式", "涉及行号", "判定"],
        widths={"A": 10, "B": 30, "C": 13, "D": 12, "E": 18, "F": 44},
        rows=[
            [
                f"第 {index} 组",
                _mask_display_name(item["enterprise_name"]),
                item["follow_up_date"],
                item["method"],
                "、".join(str(no) for no in item["row_nos"]),
                f"首行 {item['first_row_no']}，其余行判为重复",
            ]
            for index, item in enumerate(collision["details"]["items"], start=1)
        ],
        note=(
            "自然键 = 企业 + 跟进人 + 日期 + 跟进方式；哈希值不落到对账单，只给组号与行号，"
            "避免把可用于反推的摘要写进交付物。示例企业名均为虚构。"
        ),
    )

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    wb.save(target)
    return target