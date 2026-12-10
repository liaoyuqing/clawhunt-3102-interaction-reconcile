"""端到端演示：建库 → 写入虚构主数据 → 导入两批 → 对账 → 输出 JSON 与 xlsx。"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.config import Settings  # noqa: E402
from app.db import Base, build_engine, build_session_factory  # noqa: E402
from app.services.pipeline import run_demo  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="互动记录对账演示")
    parser.add_argument("--database", default="build/demo.sqlite3")
    parser.add_argument("--out-dir", default="evidence")
    parser.add_argument("--as-of", default="2026-03-01")
    args = parser.parse_args()

    settings = Settings.from_env()
    database_path = PROJECT_ROOT / args.database
    if database_path.exists():
        database_path.unlink()
    out_dir = PROJECT_ROOT / args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    engine = build_engine(f"sqlite:///{database_path.as_posix()}")
    Base.metadata.create_all(engine)
    session_factory = build_session_factory(engine)

    report_path = out_dir / "reconcile-report.json"
    xlsx_path = out_dir / "reconciliation-report.xlsx"

    with session_factory() as session:
        result = run_demo(
            session,
            org_id=settings.org_id,
            site_id=settings.site_id,
            as_of=date.fromisoformat(args.as_of),
            report_path=report_path,
            xlsx_path=xlsx_path,
        )
        session.commit()

    report = result["report"]
    counts = report["counts"]
    print("== 互动记录对账（虚构样例） ==")
    print(f"source_file      : {report['source_file']}")
    print(f"batch_id         : {report['batch_id']}")
    print(f"as_of            : {report['as_of']}")
    print(
        "counts           : "
        f"rows={counts['source_rows']} split_extra={counts['split_extra']} "
        f"created={counts['created_records']} updated={counts['updated_records']} "
        f"unchanged={counts['unchanged_records']} errors={counts['error_rows']} "
        f"duplicates={counts['duplicate_rows']}"
    )
    for check in report["checks"]:
        print(f"[{check['status']:4}] {check['order']}. {check['code']}: {check['summary']}")
    print(f"overall_status   : {report['overall_status']}")
    print(f"report_json      : {report_path}")
    print(f"report_xlsx      : {xlsx_path}")
    print(
        "SUMMARY_JSON     : "
        + json.dumps(
            {
                "batch_id": report["batch_id"],
                "overall_status": report["overall_status"],
                "counts": counts,
                "checks": {
                    check["code"]: {"status": check["status"], "metrics": check["metrics"]}
                    for check in report["checks"]
                },
            },
            ensure_ascii=False,
        )
    )
    return 0 if report["overall_status"] != "fail" else 2


if __name__ == "__main__":
    raise SystemExit(main())
