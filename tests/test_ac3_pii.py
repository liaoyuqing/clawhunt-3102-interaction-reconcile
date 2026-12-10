"""AC3：报告、对账单与入库正文均不得出现脱敏前的个人信息原值。"""
from __future__ import annotations

import json
from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy import select

from app.mappers.interaction_record_mapper import InteractionRecordMapper
from app.models import InteractionRecord
from app.pii import PII_PATTERNS, PII_MASKS
from app.services.pipeline import SAMPLE_DIR
from tests.helpers import check


def _raw_tokens() -> list[str]:
    tokens: list[str] = []
    for name in ("interactions_source.csv", "interactions_prior_batch.csv"):
        text = (SAMPLE_DIR / name).read_text(encoding="utf-8-sig")
        for _code, pattern in PII_PATTERNS:
            tokens.extend(match.group(0) for match in pattern.finditer(text))
    return sorted(set(tokens))


def test_sample_contains_pii_tokens():
    tokens = _raw_tokens()
    assert len(tokens) == 9
    assert "13900000001" in tokens
    assert "user03@example.test" in tokens


def test_report_json_never_contains_raw_values(demo):
    report_text = json.dumps(demo["report"], ensure_ascii=False)
    for token in _raw_tokens():
        assert token not in report_text, token
    pii = check(demo["report"], "PII_IN_NOTES")
    assert pii["metrics"]["rows_with_pii"] == 5
    assert pii["metrics"]["detections"] == 9
    assert pii["metrics"]["types"] == {
        "MOBILE": 4,
        "EMAIL": 3,
        "ID_CARD": 1,
        "BANK_CARD": 1,
    }
    assert pii["metrics"]["leak_count"] == 0
    assert [item["row_no"] for item in pii["details"]["rows"]] == [13, 18, 29, 44, 49]
    assert pii["details"]["leak_rows"] == []


def test_workbook_never_contains_raw_values(demo):
    assert Path(demo["xlsx_path"]).exists()
    workbook = load_workbook(demo["xlsx_path"], read_only=True, data_only=True)
    cells: list[str] = []
    for sheet in workbook.worksheets:
        for row in sheet.iter_rows(values_only=True):
            cells.extend(str(value) for value in row if value is not None)
    workbook.close()
    blob = "\n".join(cells)
    for token in _raw_tokens():
        assert token not in blob, token


def test_database_notes_are_masked(session, demo):
    records = list(session.scalars(select(InteractionRecord)))
    blob = "\n".join(record.notes for record in records)
    for token in _raw_tokens():
        assert token not in blob, token
    masked = [record for record in records if record.notes_masked]
    assert len(masked) == 5
    for record in masked:
        assert any(mask in record.notes for mask in PII_MASKS.values()), record.notes


def test_leak_detection_flags_unmasked_notes(session, demo):
    record = session.scalars(
        select(InteractionRecord).order_by(InteractionRecord.natural_key)
    ).first()
    token = _raw_tokens()[0]
    record.notes = f"回访联系方式 {token}"
    session.flush()
    mapper = InteractionRecordMapper(
        session,
        org_id=demo["org_id"],
        site_id=demo["site_id"],
        as_of=demo["report"]["as_of"],
    )
    report = mapper.reconcile(demo["batch_id"])
    pii = check(report, "PII_IN_NOTES")
    assert pii["status"] == "fail"
    assert pii["metrics"]["leak_count"] >= 1
    assert record.source_row_no in pii["details"]["leak_rows"]
    assert token not in json.dumps(pii, ensure_ascii=False)

def test_variant_pii_scan_catches_separators_and_fullwidth():
    from app.pii import scrub_text, suspect_pii

    assert suspect_pii("回访 138 0013 8000") == ["MOBILE"]
    assert suspect_pii("回访 １３９０００００００１") == ["MOBILE"]
    assert suspect_pii("回访 139-0000-0001") == ["MOBILE"]
    # 严格模式自己就能识别的连续写法不算变体，否则正常 PII 行会被整行误拒
    assert suspect_pii("回访 13900000001") == []
    assert suspect_pii("邮箱 user03@example.test") == []
    # 标点（含全角逗号）不是数字分隔符，不得把相邻字段缝成假号码
    assert suspect_pii("手机 13900000001，邮箱 user03@example.test") == []


def test_mapper_blocks_variant_pii_rows(session, demo):
    from app.mappers.source_rows import SourceRow
    from app.models import InteractionImportRow

    rows = [
        SourceRow(
            row_no=2,
            enterprise_name="北京星河科技",
            follower_name="顾南",
            method_raw="电话",
            date_raw="2026-11-01",
            notes="回访 138 0013 8000",
        )
    ]
    mapper = InteractionRecordMapper(
        session, org_id=demo["org_id"], site_id=demo["site_id"]
    )
    batch = mapper.map_batch(rows, source_file="unit-variant-pii.csv")
    stored = list(
        session.scalars(
            select(InteractionImportRow).where(InteractionImportRow.batch_id == batch.id)
        )
    )
    assert len(stored) == 1
    assert stored[0].outcome == "error"
    assert stored[0].error_code == "PII_VARIANT"
    assert mapper.summarize(batch.id).error_rows == 1

def test_split_identifiers_are_scrubbed_atomically():
    from app.pii import scrub_text, suspect_pii

    cases = {
        "回访 138 0013 8000": "[手机号]",
        "回访 139-0000-0001": "[手机号]",
        "卡号 6222 0200 0000 0000 019": "[银行卡号]",
        "证件 1101 0119 9001 0100 11": "[身份证号]",
    }
    for raw, marker in cases.items():
        scrubbed, hits = scrub_text(raw)
        assert marker in scrubbed, (raw, scrubbed)
        # 整串一次性替换：不得残留「013 8000」这类碎片
        assert suspect_pii(scrubbed) == [], (raw, scrubbed)
        assert hits

    # 标点不能当分隔符，两段不同 PII 各自脱敏、不得互相缝合成假号码
    scrubbed, hits = scrub_text("手机 13900000001，邮箱 user@example.test")
    assert scrubbed == "手机 [手机号]，邮箱 [邮箱]"
    assert hits == ["MOBILE", "EMAIL"]
