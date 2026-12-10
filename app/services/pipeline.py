from __future__ import annotations

import csv
from datetime import date
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..mappers.interaction_record_mapper import InteractionRecordMapper
from ..mappers.source_rows import read_source_file
from ..models import Follower, MemberEnterprise
from ..normalize import normalize_name

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_DIR = PROJECT_ROOT / "samples"
DEFAULT_AS_OF = date(2026, 3, 1)


def _read_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def seed_reference_data(session: Session, *, org_id: UUID, site_id: UUID) -> None:
    """写入虚构会员企业与跟进人主数据（幂等）。"""
    existing = session.scalar(
        select(MemberEnterprise.id).where(MemberEnterprise.org_id == org_id).limit(1)
    )
    if existing is None:
        for row in _read_rows(SAMPLE_DIR / "members.csv"):
            session.add(
                MemberEnterprise(
                    org_id=org_id,
                    site_id=site_id,
                    name=row["name"].strip(),
                    legal_name=(row.get("legal_name") or "").strip() or None,
                    name_normalized=normalize_name(row["name"]),
                    status=(row.get("status") or "active").strip(),
                    external_ref=(row.get("external_ref") or "").strip() or None,
                )
            )
    follower_exists = session.scalar(
        select(Follower.id).where(Follower.org_id == org_id).limit(1)
    )
    if follower_exists is None:
        for row in _read_rows(SAMPLE_DIR / "followers.csv"):
            session.add(
                Follower(
                    org_id=org_id,
                    site_id=site_id,
                    display_name=row["name"].strip(),
                    name_normalized=normalize_name(row["name"]),
                    status=(row.get("status") or "active").strip(),
                    external_ref=(row.get("external_ref") or "").strip() or None,
                )
            )
    session.flush()


def import_csv(session: Session, mapper: InteractionRecordMapper, path: str | Path):
    rows, _text, sha256 = read_source_file(path)
    return mapper.map_batch(rows, source_file=Path(path).name, file_sha256=sha256)


def run_demo(
    session: Session,
    *,
    org_id: UUID,
    site_id: UUID,
    as_of: date = DEFAULT_AS_OF,
    report_path: str | Path | None = None,
    xlsx_path: str | Path | None = None,
) -> dict:
    seed_reference_data(session, org_id=org_id, site_id=site_id)
    mapper = InteractionRecordMapper(
        session, org_id=org_id, site_id=site_id, created_by="demo", as_of=as_of
    )
    prior = import_csv(session, mapper, SAMPLE_DIR / "interactions_prior_batch.csv")
    batch = import_csv(session, mapper, SAMPLE_DIR / "interactions_source.csv")
    report = mapper.reconcile(
        batch.id,
        as_of=as_of,
        report_path=report_path,
        xlsx_path=xlsx_path,
    )
    return {
        "org_id": org_id,
        "site_id": site_id,
        "prior_batch_id": prior.id,
        "batch_id": batch.id,
        "report": report,
    }
