from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import dataclass
from pathlib import Path

HEADER_FIELDS: dict[str, str] = {
    "企业名称": "enterprise_name",
    "跟进人": "follower_name",
    "跟进方式": "method_raw",
    "跟进日期": "date_raw",
    "备注": "notes",
}


class SourceFormatError(ValueError):
    """源文件表头不符合约定。"""


@dataclass(frozen=True)
class SourceRow:
    row_no: int
    enterprise_name: str
    follower_name: str
    method_raw: str
    date_raw: str
    notes: str


def rows_from_csv_text(text: str, *, start_line: int = 2) -> list[SourceRow]:
    """按 CSV 物理行号（表头为第 1 行）编号，空行跳过但保留行号。"""
    reader = csv.DictReader(io.StringIO(text))
    fieldnames = reader.fieldnames or []
    missing = [name for name in HEADER_FIELDS if name not in fieldnames]
    if missing:
        raise SourceFormatError("缺少表头列: " + "、".join(missing))
    rows: list[SourceRow] = []
    for offset, record in enumerate(reader):
        row_no = start_line + offset
        values = {key: (record.get(key) or "").strip() for key in HEADER_FIELDS}
        if not any(values.values()):
            continue
        rows.append(
            SourceRow(
                row_no=row_no,
                enterprise_name=values["企业名称"],
                follower_name=values["跟进人"],
                method_raw=values["跟进方式"],
                date_raw=values["跟进日期"],
                notes=values["备注"],
            )
        )
    return rows


def read_source_file(path: str | Path) -> tuple[list[SourceRow], str, str]:
    """读取源文件，返回 (行列表, UTF-8 文本, 原始字节 sha256)。"""
    raw = Path(path).read_bytes()
    text = raw.decode("utf-8-sig")
    return rows_from_csv_text(text), text, hashlib.sha256(raw).hexdigest()
