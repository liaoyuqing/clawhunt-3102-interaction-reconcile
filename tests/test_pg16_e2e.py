"""PG16 端到端（有 DATABASE_URL 时真跑，否则 skip）。

自动化默认用 SQLite 保证零依赖可复现；本用例证明同一套代码在真实 PostgreSQL 16 上
迁移、导入、对账结果与 SQLite 一致。设置 DATABASE_URL 后运行：

    DATABASE_URL=postgresql+psycopg://... python -m pytest tests/test_pg16_e2e.py -q
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PG_URL = os.environ.get("DATABASE_URL", "")

pytestmark = pytest.mark.skipif(
    not PG_URL.startswith("postgresql"),
    reason="未设置 PostgreSQL DATABASE_URL，跳过 PG16 端到端",
)


def test_pg16_end_to_end():
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "scripts" / "pg16_e2e.py")],
        cwd=str(PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    output = (proc.stdout or "") + (proc.stderr or "")
    assert proc.returncode == 0, output[-2000:]
    assert "PostgreSQL 16" in output, output[-2000:]
    assert "RESULT: PG16 END-TO-END OK" in output, output[-2000:]
