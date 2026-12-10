from __future__ import annotations

import hashlib
from datetime import date
from uuid import UUID


def build_natural_key(
    enterprise_id: UUID, follower_id: UUID, occurred_on: date, method: str
) -> str:
    """自然键：企业 + 跟进人 + 日期 + 跟进方式，用于识别重复互动。"""
    payload = f"{enterprise_id}|{follower_id}|{occurred_on.isoformat()}|{method}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def short_key(natural_key: str, length: int = 12) -> str:
    return natural_key[:length]
