from __future__ import annotations

from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Follower, MemberEnterprise
from .normalize import normalize_name


class CrmDirectory(Protocol):
    """S2-CRM 只读目录接口。真实对接时实现同样的两个方法即可替换接口桩。"""

    def resolve_enterprise(self, raw_name: str) -> UUID | None: ...

    def resolve_follower(self, raw_name: str) -> UUID | None: ...


class CrmStub:
    """接口桩：从本库的会员企业/跟进人投影表解析，不发起任何外部调用。"""

    def __init__(self, session: Session, org_id: UUID, site_id: UUID) -> None:
        self.session = session
        self.org_id = org_id
        self.site_id = site_id
        self._enterprises: dict[str, UUID] | None = None
        self._followers: dict[str, UUID] | None = None

    def _load(self) -> None:
        if self._enterprises is not None and self._followers is not None:
            return
        enterprises: dict[str, UUID] = {}
        rows = self.session.scalars(
            select(MemberEnterprise).where(
                MemberEnterprise.org_id == self.org_id,
                MemberEnterprise.deleted_at.is_(None),
            )
        )
        for enterprise in rows:
            for value in (enterprise.name, enterprise.legal_name):
                if value:
                    enterprises.setdefault(normalize_name(value), enterprise.id)
        followers: dict[str, UUID] = {}
        for follower in self.session.scalars(
            select(Follower).where(
                Follower.org_id == self.org_id, Follower.deleted_at.is_(None)
            )
        ):
            followers.setdefault(normalize_name(follower.display_name), follower.id)
        self._enterprises = enterprises
        self._followers = followers

    def resolve_enterprise(self, raw_name: str) -> UUID | None:
        self._load()
        return (self._enterprises or {}).get(normalize_name(raw_name))

    def resolve_follower(self, raw_name: str) -> UUID | None:
        self._load()
        return (self._followers or {}).get(normalize_name(raw_name))
