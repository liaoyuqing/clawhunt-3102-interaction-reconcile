"""跑一遍端到端演示，汇总 AC1–AC4 的可复核证据并写入 docs/checks/ac-states.log。"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from openpyxl import load_workbook  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.config import DEFAULT_ORG_ID, DEFAULT_SITE_ID  # noqa: E402
from app.db import Base, build_engine, build_session_factory  # noqa: E402
from app.models import InteractionRecord  # noqa: E402
from app.pii import PII_PATTERNS  # noqa: E402
from app.services.pipeline import DEFAULT_AS_OF, SAMPLE_DIR, run_demo  # noqa: E402

LOG_PATH = PROJECT_ROOT / "docs" / "checks" / "ac-states.log"
OUT_DIR = PROJECT_ROOT / "build" / "ac-evidence"


def get_check(report: dict, code: str) -> dict:
    for item in report["checks"]:
        if item["code"] == code:
            return item
    raise SystemExit(f"报告缺少检查项: {code}")


def raw_pii_tokens() -> list[str]:
    tokens: list[str] = []
    for name in ("interactions_source.csv", "interactions_prior_batch.csv"):
        text = (SAMPLE_DIR / name).read_text(encoding="utf-8-sig")
        for _code, pattern in PII_PATTERNS:
            tokens.extend(match.group(0) for match in pattern.finditer(text))
    return sorted(set(tokens))


def workbook_blob(path: Path) -> str:
    workbook = load_workbook(path, read_only=True, data_only=True)
    values: list[str] = []
    for sheet in workbook.worksheets:
        for row in sheet.iter_rows(values_only=True):
            values.extend(str(value) for value in row if value is not None)
    workbook.close()
    return "\n".join(values)


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    database_path = OUT_DIR / "ac.sqlite3"
    if database_path.exists():
        database_path.unlink()
    report_path = OUT_DIR / "reconcile-report.json"
    xlsx_path = OUT_DIR / "reconciliation-report.xlsx"

    engine = build_engine(f"sqlite:///{database_path.as_posix()}")
    Base.metadata.create_all(engine)
    factory = build_session_factory(engine)
    tokens = raw_pii_tokens()
    lines: list[str] = []
    passed = 0

    with factory() as session:
        result = run_demo(
            session,
            org_id=DEFAULT_ORG_ID,
            site_id=DEFAULT_SITE_ID,
            as_of=DEFAULT_AS_OF,
            report_path=report_path,
            xlsx_path=xlsx_path,
        )
        session.commit()
        report = result["report"]

        matrix = get_check(report, "FOLLOWUP_METHOD_MONTH_MATRIX")
        cells = [
            cell
            for method in matrix["details"]["methods"]
            for cell in method["cells"].values()
        ]
        ac1_ok = (
            matrix["status"] == "pass"
            and matrix["metrics"]["mismatched_cells"] == 0
            and matrix["metrics"]["cells"] == len(cells) == 30
            and all(cell["source"] == cell["database"] for cell in cells)
        )
        passed += ac1_ok
        lines.append(f"AC1 矩阵逐格一致：{'PASS' if ac1_ok else 'FAIL'}")
        lines.append(
            "  "
            + f"{matrix['metrics']['cells']} 格 / {matrix['metrics']['mismatched_cells']} 格不一致 / "
            + f"源文件 {matrix['metrics']['source_total']} 条 = 入库 {matrix['metrics']['database_total']} 条"
        )
        lines.append(
            "  证据: build/ac-evidence/reconcile-report.json#checks[FOLLOWUP_METHOD_MONTH_MATRIX]"
        )

        orphan = get_check(report, "ORPHAN_INTERACTIONS")
        orphan_nos = [item["row_no"] for item in orphan["details"]["items"]]
        ac2_ok = orphan_nos == [6, 19, 33, 45] and orphan["metrics"]["orphan_count"] == 4
        passed += ac2_ok
        lines.append(f"AC2 孤儿互动 4 条：{'PASS' if ac2_ok else 'FAIL'}")
        lines.append("  行号 " + ", ".join(str(no) for no in orphan_nos))
        for item in orphan["details"]["items"]:
            lines.append(
                f"  行 {item['row_no']}: {item['enterprise_name']} / "
                f"{item['follow_up_date']} / {item['method']} / {item['follower_name']}"
            )
        lines.append(
            "  证据: build/ac-evidence/reconcile-report.json#checks[ORPHAN_INTERACTIONS]"
        )

        pii = get_check(report, "PII_IN_NOTES")
        report_text = json.dumps(report, ensure_ascii=False)
        xlsx_text = workbook_blob(xlsx_path)
        db_notes = "\n".join(session.scalars(select(InteractionRecord.notes)))
        leaked_in_report = [token for token in tokens if token in report_text]
        leaked_in_xlsx = [token for token in tokens if token in xlsx_text]
        leaked_in_db = [token for token in tokens if token in db_notes]
        ac3_ok = (
            pii["metrics"]["leak_count"] == 0
            and not leaked_in_report
            and not leaked_in_xlsx
            and not leaked_in_db
        )
        passed += ac3_ok
        lines.append(f"AC3 报告/对账单/数据库无 PII 原值：{'PASS' if ac3_ok else 'FAIL'}")
        lines.append(
            f"  {pii['metrics']['rows_with_pii']} 条正文触发 "
            f"{pii['metrics']['detections']} 次命中，leak_count={pii['metrics']['leak_count']}；"
            f"扫描 {len(tokens)} 个原值"
        )
        lines.append(
            f"  报告命中 {len(leaked_in_report)} / xlsx 命中 {len(leaked_in_xlsx)} / "
            f"数据库命中 {len(leaked_in_db)}"
        )
        lines.append("  证据: build/ac-evidence/reconcile-report.json#checks[PII_IN_NOTES]")

        ac4_ok = report["check_count"] == 7 and len(report["checks"]) == 7
        passed += ac4_ok
        lines.append(f"AC4 7 项检查齐全：{'PASS' if ac4_ok else 'FAIL'}")
        lines.append("  " + ", ".join(report["check_codes"]))
        lines.append("  证据: build/ac-evidence/reconcile-report.json#check_codes")

    engine.dispose()
    header = [
        "# 订单 3102 验收证据（自动生成，请勿手改）",
        f"# 生成时间: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        "# 命令: python scripts/collect_ac_evidence.py",
        f"# 数据库: {database_path.relative_to(PROJECT_ROOT).as_posix()}",
        f"# 报告: {report_path.relative_to(PROJECT_ROOT).as_posix()}",
        f"# 对账单: {xlsx_path.relative_to(PROJECT_ROOT).as_posix()}",
        "",
    ]
    footer = ["", f"结论: {passed}/4 PASS"]
    text = "\n".join(header + lines + footer) + "\n"
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOG_PATH.write_text(text, encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print(text)
    return 0 if passed == 4 else 2


if __name__ == "__main__":
    raise SystemExit(main())
