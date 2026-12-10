"""PG16 端到端：在真实 PostgreSQL 16 上建 schema、跑迁移、导入并出报告。

只用环境变量取连接串，不写死任何口令：
    DATABASE_URL=postgresql+psycopg://<user>:<pwd>@<host>:<port>/<db> python scripts/pg16_e2e.py

做法：为本次运行创建**一次性独立 schema**（前缀 clawhunt_ + 时间戳，绝不 DROP 任何既有 schema），
把 search_path 固定在该 schema，再执行 alembic 迁移、导入两批虚构样例、跑对账钩子并输出
JSON/xlsx，比对计数值后自行清理本次创建的 schema。
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import quote

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy import create_engine, text  # noqa: E402

from app.config import Settings  # noqa: E402
from app.db import build_engine, build_session_factory  # noqa: E402
from app.services.pipeline import run_demo  # noqa: E402

_STAMP = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
SCHEMA = os.environ.get("CLAWHUNT_SCHEMA") or f"clawhunt_e2e_{_STAMP}"
if not SCHEMA.startswith("clawhunt_"):
    print("schema 名必须以 clawhunt_ 开头，拒绝执行以免影响既有数据")
    raise SystemExit(2)
EXPECTED = {
    "source_rows": 48,
    "split_extra": 6,
    "created_records": 31,
    "updated_records": 4,
    "unchanged_records": 6,
    "error_rows": 10,
    "duplicate_rows": 3,
}


def with_search_path(url: str, schema: str) -> str:
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}options={quote('-csearch_path=' + schema)}"


def main() -> int:
    base_url = os.environ.get("DATABASE_URL", "")
    if not base_url.startswith("postgresql"):
        print("DATABASE_URL 不是 postgresql 连接串，跳过 PG16 端到端")
        return 2

    admin = create_engine(base_url, future=True)
    with admin.begin() as conn:
        # 只新建一次性 schema；样例的 31 新增 / 6 未变化只在空库首次导入成立，
        # 因此每次都从新 schema 起跑，但绝不 DROP 既有 schema（不做破坏性清理）。
        conn.execute(text(f'CREATE SCHEMA "{SCHEMA}"'))
        version = conn.execute(text("select version()")).scalar_one()
    admin.dispose()
    print("PG:", version.split(" on ")[0])

    url = with_search_path(base_url, SCHEMA)
    os.environ["DATABASE_URL"] = url

    from alembic import command
    from alembic.config import Config

    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(cfg, "head")
    print("alembic:", "upgrade head OK")

    engine = build_engine(url)
    settings = Settings.from_env()
    out_dir = PROJECT_ROOT / "evidence" / "pg16"
    out_dir.mkdir(parents=True, exist_ok=True)

    with build_session_factory(engine)() as session:
        result = run_demo(
            session,
            org_id=settings.org_id,
            site_id=settings.site_id,
            as_of=date(2026, 3, 1),
            report_path=out_dir / "reconcile-report.json",
            xlsx_path=out_dir / "reconciliation-report.xlsx",
        )
        session.commit()

    report = result["report"]
    counts = report["counts"]
    print("counts:", json.dumps(counts, ensure_ascii=False))
    print("checks:", " ".join(f"{c['code']}={c['status']}" for c in report["checks"]))
    print("overall_status:", report["overall_status"])

    wrong = {k: (EXPECTED[k], counts.get(k)) for k in EXPECTED if counts.get(k) != EXPECTED[k]}
    if wrong:
        print("MISMATCH:", wrong)
        return 1

    stuck = [c["code"] for c in report["checks"] if c["status"] == "fail"]
    if stuck:
        print("FAILED_CHECKS:", stuck)
        return 1

    engine.dispose()
    # 只清理本脚本自己创建的 schema（前缀已校验），失败也不影响既有数据
    cleanup = create_engine(base_url, future=True)
    with cleanup.begin() as conn:
        conn.execute(text(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE'))
    cleanup.dispose()
    print("RESULT: PG16 END-TO-END OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
