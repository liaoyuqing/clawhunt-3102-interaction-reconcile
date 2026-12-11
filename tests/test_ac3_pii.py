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

def test_residual_scan_is_fail_closed():
    """白名单之外的号段/卡 BIN 脱敏后会残留，扫描必须能识别出来。"""
    from app.pii import detect_pii, residual_pii, scrub_text

    # 15 位 Amex 卡号不匹配身份证(18)/银行卡白名单写法/手机(11)，脱敏后原样残留
    scrubbed, hits = scrub_text("卡号 378282246310005")
    assert hits == []
    assert residual_pii(scrubbed) == ["UNCLASSIFIED_DIGITS"]
    # 被白名单覆盖的写法脱敏后必须干净
    for raw in ("13900000001", "110101199001010011", "6222020000000000019"):
        assert residual_pii(scrub_text(raw)[0]) == [], raw
    # 匹配不到的白名单邮箱写法（无 TLD）也要被兜住
    assert residual_pii("联系 user@localhost") == []
    # 固话/座机不在四类白名单里，残留扫描同样拒收
    assert residual_pii("座机 010-12345678") == ["UNCLASSIFIED_LANDLINE"]
    assert residual_pii("座机 0571 88889999") == ["UNCLASSIFIED_LANDLINE"]
    # 业务日期（跟进日期、对账基准日）不是 PII，不得误拒
    assert residual_pii("回访日期 2026-01-01") == []
    assert residual_pii("基准日 2026-03-01 起算") == []
    # 紧凑日期 / 时间戳（YYYYMMDD、YYYYMMDDhhmmss）同样放行，只有非日期形状的长数字才拒收
    assert residual_pii("基准日 20260301") == []
    assert residual_pii("导出时间 20260301120000") == []
    # 15 位旧身份证（1999 年前签发）：中段是合法月日，按证件处理，脱敏后必须干净
    assert residual_pii(scrub_text("证件 110101900101001")[0]) == []
    assert scrub_text("证件 110101900101001")[1] == ["ID_CARD"]
    # 但 15 位业务编号（中段不是月日）不能误判成证件
    assert detect_pii("客户号 123456789012345") == []
    # 业务编号（客户号、合同号、批次号）不是 PII：形状不过 Luhn、也不是手机号段，放行
    assert residual_pii("客户号 12345678901234") == []
    assert residual_pii("合同号 202612345678901") == []
    # 但真卡号（过 Luhn）与手机号段即使不在白名单写法里也要拒收
    assert residual_pii("卡号 4111111111111111") == ["UNCLASSIFIED_DIGITS"]
    assert residual_pii("卡号 5500005555555559") == ["UNCLASSIFIED_DIGITS"]
    assert residual_pii("手机 13912345678") == ["UNCLASSIFIED_DIGITS"]


def test_mapper_blocks_residual_pii_rows(session, demo):
    """未被四类规则覆盖的数字串落进备注时，整行拒收而不是原文入库。"""
    from app.mappers.source_rows import SourceRow
    from app.models import InteractionImportRow, InteractionRecord

    rows = [
        SourceRow(
            row_no=2,
            enterprise_name="北京星河科技",
            follower_name="顾南",
            method_raw="电话",
            date_raw="2026-11-01",
            notes="卡号 378282246310005",
        )
    ]
    mapper = InteractionRecordMapper(
        session, org_id=demo["org_id"], site_id=demo["site_id"]
    )
    batch = mapper.map_batch(rows, source_file="unit-residual-pii.csv")
    stored = list(
        session.scalars(
            select(InteractionImportRow).where(InteractionImportRow.batch_id == batch.id)
        )
    )
    assert len(stored) == 1
    assert stored[0].outcome == "error"
    assert stored[0].error_code == "PII_RESIDUAL"
    assert mapper.summarize(batch.id).error_rows == 1
    # 该行不产生任何新记录：原值既不进记录正文，也不进批次行
    blob = "\n".join(r.notes for r in session.scalars(select(InteractionRecord)))
    assert "378282246310005" not in blob
    assert "378282246310005" not in str(stored[0].__dict__)


def test_business_numbers_in_notes_are_not_rejected(session, demo):
    """客户号/合同号是业务编号而非 PII：残留扫描不得把它们误判成拒收理由。"""
    from app.mappers.source_rows import SourceRow
    from app.models import InteractionImportRow

    rows = [
        SourceRow(
            row_no=2,
            enterprise_name="瀚川精工",
            follower_name="陈立",
            method_raw="电话",
            date_raw="2026-12-30",
            notes="客户号 12345678901234 合同号 202612345678901",
        )
    ]
    mapper = InteractionRecordMapper(
        session, org_id=demo["org_id"], site_id=demo["site_id"]
    )
    batch = mapper.map_batch(rows, source_file="unit-business-ids.csv")
    stored = list(
        session.scalars(
            select(InteractionImportRow).where(InteractionImportRow.batch_id == batch.id)
        )
    )
    assert len(stored) == 1
    assert stored[0].outcome == "create"
    assert stored[0].error_code is None
    assert mapper.summarize(batch.id).error_rows == 0


def test_split_identifiers_are_scrubbed_atomically():
    from app.pii import scrub_text, suspect_pii

    cases = {
        "回访 138 0013 8000": "[手机号]",
        "回访 139-0000-0001": "[手机号]",
        "卡号 6222 0200 0000 0000 019": "[银行卡号]",
        # 16 位信用卡：整串与分组两种写法都必须命中且不留碎片
        "信用卡 6222020000000000": "[银行卡号]",
        "信用卡 6222 0200 0000 0000": "[银行卡号]",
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

def test_nested_long_digit_string_leaves_no_fragment():
    """长串里套着短号段（重叠/嵌套）时反复扫描，不得留下残片。"""
    from app.pii import residual_pii, scrub_text, suspect_pii

    raw = "合并备注 6222020000000000199 与 110101199001010011"
    scrubbed, hits = scrub_text(raw)
    assert "6222020000000000199" not in scrubbed
    assert "110101199001010011" not in scrubbed
    assert residual_pii(scrubbed) == [], scrubbed
    assert suspect_pii(scrubbed) == [], scrubbed
    assert hits