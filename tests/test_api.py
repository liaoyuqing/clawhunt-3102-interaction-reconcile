"""FastAPI 端点：正常对账、写 xlsx、表头错误返回 422。"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.config import DEFAULT_ORG_ID, DEFAULT_SITE_ID
from app.services.pipeline import seed_reference_data

CSV_HEADER = "企业名称,跟进人,跟进方式,跟进日期,备注\n"
CSV_OK = (
    CSV_HEADER
    + "瀚川精工,陈立,拜访,2025-09-09,首次到访\n"
    + "青禾生物,周敏,电话+邮件,2025-09-12,季度回访\n"
    + "星野文旅,许安,邮件,2025-09-23,发送活动方案\n"
)

# 测试用的固定假凭据；真实凭据只从环境变量注入，仓库内不出现任何真实值。
TEST_TOKEN = "test-internal-token"


@pytest.fixture()
def app_factory(session_factory, tmp_path):
    with session_factory() as session:
        seed_reference_data(session, org_id=DEFAULT_ORG_ID, site_id=DEFAULT_SITE_ID)
        session.commit()

    def build(internal_token: str | None = TEST_TOKEN):
        return create_app(
            session_factory,
            org_id=DEFAULT_ORG_ID,
            site_id=DEFAULT_SITE_ID,
            report_dir=tmp_path,
            default_as_of=date(2026, 3, 1),
            internal_token=internal_token,
        )

    return build


@pytest.fixture()
def client(app_factory):
    app = app_factory()
    with TestClient(app) as test_client:
        test_client.headers["X-Internal-Token"] = TEST_TOKEN
        yield test_client


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_reconcile_endpoint_requires_internal_token(app_factory):
    """内部批处理端点不接受匿名调用：没有凭据头直接 401。"""
    with TestClient(app_factory()) as anonymous:
        response = anonymous.post(
            "/api/v1/interaction-imports/reconcile",
            json={"csv_text": CSV_OK},
        )
    assert response.status_code == 401
    assert "内部凭据" in response.json()["detail"]


def test_reconcile_endpoint_rejects_wrong_token(app_factory):
    with TestClient(app_factory()) as wrong:
        response = wrong.post(
            "/api/v1/interaction-imports/reconcile",
            json={"csv_text": CSV_OK},
            headers={"X-Internal-Token": "not-the-configured-token"},
        )
    assert response.status_code == 401


def test_reconcile_endpoint_503_when_token_not_configured(app_factory):
    """服务端未配置凭据时默认拒绝（fail closed），不能退化成匿名可用。"""
    with TestClient(app_factory(internal_token=None)) as unconfigured:
        response = unconfigured.post(
            "/api/v1/interaction-imports/reconcile",
            json={"csv_text": CSV_OK},
            headers={"X-Internal-Token": "anything"},
        )
    assert response.status_code == 503


def test_reconcile_endpoint_returns_seven_checks(client):
    response = client.post(
        "/api/v1/interaction-imports/reconcile",
        json={"csv_text": CSV_OK, "source_file": "api-test.csv"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["counts"]["source_rows"] == 3
    assert body["counts"]["split_extra"] == 1
    assert len(body["checks"]) == 7
    assert [item["code"] for item in body["checks"]] == [
        "CONSERVATION",
        "FOLLOWUP_METHOD_MONTH_MATRIX",
        "ORPHAN_INTERACTIONS",
        "UNMATCHED_FOLLOWERS",
        "PII_IN_NOTES",
        "MEMBER_COVERAGE",
        "NATURAL_KEY_COLLISION",
    ]
    assert body["overall_status"] == "pass"
    assert body["xlsx_path"] is None


def test_reconcile_endpoint_writes_xlsx(client):
    response = client.post(
        "/api/v1/interaction-imports/reconcile",
        json={"csv_text": CSV_OK, "write_xlsx": True},
    )
    assert response.status_code == 200
    xlsx_path = response.json()["xlsx_path"]
    assert xlsx_path and xlsx_path.endswith(".xlsx")
    assert Path(xlsx_path).exists()


def test_reconcile_endpoint_rejects_bad_header(client):
    response = client.post(
        "/api/v1/interaction-imports/reconcile",
        json={"csv_text": "a,b,c\n1,2,3\n"},
    )
    assert response.status_code == 422
    assert "缺少表头列" in response.json()["detail"]


def test_reconcile_endpoint_rejects_empty_body(client):
    response = client.post(
        "/api/v1/interaction-imports/reconcile",
        json={"csv_text": CSV_HEADER},
    )
    assert response.status_code == 422

def test_reconcile_endpoint_rejects_out_of_range_as_of(client):
    """基准日越界会让 180 天覆盖窗口失真，必须 422 而不是静默接受。"""
    too_early = client.post(
        "/api/v1/interaction-imports/reconcile",
        json={"csv_text": CSV_OK, "as_of": "1999-12-31"},
    )
    assert too_early.status_code == 422
    in_future = client.post(
        "/api/v1/interaction-imports/reconcile",
        json={"csv_text": CSV_OK, "as_of": "2999-01-01"},
    )
    assert in_future.status_code == 422
    ok = client.post(
        "/api/v1/interaction-imports/reconcile",
        json={"csv_text": CSV_OK, "as_of": "2026-03-01"},
    )
    assert ok.status_code == 200
    assert ok.json()["counts"]["source_rows"] == 3

def test_reconcile_rolls_back_when_report_raises(client, monkeypatch):
    """对账抛错时整批回滚：不留下已写入的批次与记录（同一事务）。"""
    from app.mappers import interaction_record_mapper as mod

    original = mod.InteractionRecordMapper.reconcile

    def boom(self, *args, **kwargs):
        raise RuntimeError("report failed")

    monkeypatch.setattr(mod.InteractionRecordMapper, "reconcile", boom)
    with pytest.raises(RuntimeError):
        client.post(
            "/api/v1/interaction-imports/reconcile",
            json={"csv_text": CSV_OK, "source_file": "rollback.csv"},
        )
    monkeypatch.setattr(mod.InteractionRecordMapper, "reconcile", original)

    from sqlalchemy import select

    from app.models import InteractionImportBatch

    with client.app.state.session_factory() as session:
        assert session.scalars(select(InteractionImportBatch)).all() == []
