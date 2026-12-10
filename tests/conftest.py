from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import DEFAULT_ORG_ID, DEFAULT_SITE_ID  # noqa: E402
from app.db import Base, build_engine, build_session_factory  # noqa: E402
from app.services.pipeline import DEFAULT_AS_OF, run_demo  # noqa: E402


@pytest.fixture()
def engine():
    engine = build_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture()
def session_factory(engine):
    return build_session_factory(engine)


@pytest.fixture()
def session(session_factory):
    with session_factory() as session:
        yield session
        session.rollback()


@pytest.fixture()
def demo(session, tmp_path):
    report_path = tmp_path / "reconcile-report.json"
    xlsx_path = tmp_path / "reconciliation-report.xlsx"
    result = run_demo(
        session,
        org_id=DEFAULT_ORG_ID,
        site_id=DEFAULT_SITE_ID,
        as_of=DEFAULT_AS_OF,
        report_path=report_path,
        xlsx_path=xlsx_path,
    )
    session.commit()
    result["report_path"] = report_path
    result["xlsx_path"] = xlsx_path
    return result


@pytest.fixture()
def org_id():
    return DEFAULT_ORG_ID


@pytest.fixture()
def site_id():
    return DEFAULT_SITE_ID
