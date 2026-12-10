from __future__ import annotations

from datetime import date
from pathlib import Path
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from .mappers.interaction_record_mapper import InteractionRecordMapper
from .mappers.source_rows import SourceFormatError, rows_from_csv_text


# 单段文本上限：超过即 422，不进入解析与写库（防止超大 csv_text 撑爆内存）
MAX_TEXT_LEN = 2_000_000


class ReconcileRequest(BaseModel):
    csv_text: str = Field(
        ...,
        max_length=MAX_TEXT_LEN,
        description="源文件 CSV 全文（UTF-8），上限 2,000,000 字符",
    )
    source_file: str = Field("interactions_source.csv", max_length=256)
    as_of: date | None = Field(None, description="对账基准日，默认服务配置")
    write_xlsx: bool = Field(False, description="是否同时生成 xlsx 对账单")

    @field_validator("as_of")
    @classmethod
    def _check_as_of(cls, value: date | None) -> date | None:
        """基准日只接受 2000-01-01 起、且不晚于今天：越界会让 180 天覆盖窗口失真。"""
        if value is None:
            return None
        if value < date(2000, 1, 1):
            raise ValueError("as_of 早于 2000-01-01，超出业务数据范围")
        if value > date.today():
            raise ValueError("as_of 不能晚于今天")
        return value


def create_app(
    session_factory,
    *,
    org_id: UUID,
    site_id: UUID,
    report_dir: str | Path | None = None,
    default_as_of: date | None = None,
) -> FastAPI:
    """工厂函数便于测试注入 session factory；生产由 uvicorn 调用。"""

    app = FastAPI(title="互动记录对账服务", version="1.0.0")
    app.state.session_factory = session_factory
    app.state.org_id = org_id
    app.state.site_id = site_id
    app.state.report_dir = Path(report_dir or "build/reports")
    app.state.default_as_of = default_as_of or date.today()

    def get_session(request: Request):
        session: Session = request.app.state.session_factory()
        try:
            yield session
        finally:
            session.close()

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.post("/api/v1/interaction-imports/reconcile")
    def reconcile(
        payload: ReconcileRequest,
        request: Request,
        session: Session = Depends(get_session),
    ) -> dict:
        try:
            rows = rows_from_csv_text(payload.csv_text)
        except SourceFormatError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if not rows:
            raise HTTPException(status_code=422, detail="源文件没有数据行")

        mapper = InteractionRecordMapper(
            session,
            org_id=request.app.state.org_id,
            site_id=request.app.state.site_id,
            created_by="api",
            as_of=payload.as_of or request.app.state.default_as_of,
        )
        batch = mapper.map_batch(rows, source_file=payload.source_file)

        xlsx_path = None
        if payload.write_xlsx:
            target = (
                Path(request.app.state.report_dir)
                / f"reconcile-{batch.id}.xlsx"
            ).resolve()
            mapper.reconcile(batch.id, as_of=payload.as_of, xlsx_path=target)
            xlsx_path = str(target)
        report = mapper.reconcile(batch.id, as_of=payload.as_of)
        # 写入与对账在同一事务内：对账抛错则整体回滚，不留半成品批次；
        # reconcile() 本身只读（build_report 仅 SELECT），不写库、不发外部请求。
        session.commit()

        return {
            "batch_id": str(batch.id),
            "overall_status": report["overall_status"],
            "counts": report["counts"],
            "checks": [
                {
                    "order": check["order"],
                    "code": check["code"],
                    "title": check["title"],
                    "status": check["status"],
                    "summary": check["summary"],
                }
                for check in report["checks"]
            ],
            "xlsx_path": xlsx_path,
        }

    return app