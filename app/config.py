from __future__ import annotations

import os
from dataclasses import dataclass
from uuid import UUID

# 虚构样例使用的固定组织/站点标识，可通过环境变量覆盖。
DEFAULT_ORG_ID = UUID("6f1c2d84-0c1a-4c1e-9d0b-2b9a5f3f7a01")
DEFAULT_SITE_ID = UUID("0d9a3b52-7c4e-4a2f-8c61-5c2f2d6b8e02")


def _env_uuid(name: str, default: UUID) -> UUID:
    raw = os.environ.get(name)
    if not raw:
        return default
    return UUID(raw)


@dataclass(frozen=True)
class Settings:
    """运行配置，全部来自环境变量，不读取任何配置文件中的密钥。"""

    database_url: str
    org_id: UUID
    site_id: UUID
    report_dir: str
    internal_token: str | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=os.environ.get("DATABASE_URL", "sqlite:///./build/demo.sqlite3"),
            org_id=_env_uuid("INTERACTION_ORG_ID", DEFAULT_ORG_ID),
            site_id=_env_uuid("INTERACTION_SITE_ID", DEFAULT_SITE_ID),
            report_dir=os.environ.get("INTERACTION_REPORT_DIR", "./build/reports"),
            # 内部批处理端点的凭据；未配置时端点返回 503，不接受匿名调用。
            internal_token=os.environ.get("INTERACTION_INTERNAL_TOKEN") or None,
        )
