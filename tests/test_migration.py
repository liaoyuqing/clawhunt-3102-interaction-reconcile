"""Alembic 迁移可在空库上跑到 head，并创建 5 张业务表与统一字段。"""
from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_alembic_upgrade_creates_schema(tmp_path, monkeypatch):
    database_path = tmp_path / "migrated.sqlite3"
    url = f"sqlite:///{database_path.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    command.upgrade(config, "head")

    engine = create_engine(url)
    inspector = inspect(engine)
    assert set(inspector.get_table_names()) == {
        "alembic_version",
        "member_enterprises",
        "followers",
        "interaction_import_batches",
        "interaction_import_rows",
        "interaction_records",
    }
    columns = {column["name"] for column in inspector.get_columns("interaction_records")}
    for name in (
        "id",
        "org_id",
        "site_id",
        "created_at",
        "created_by",
        "updated_at",
        "deleted_at",
        "import_row_id",
    ):
        assert name in columns
    engine.dispose()


def test_alembic_downgrade_removes_tables(tmp_path, monkeypatch):
    database_path = tmp_path / "downgraded.sqlite3"
    url = f"sqlite:///{database_path.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    engine = create_engine(url)
    tables = set(inspect(engine).get_table_names())
    engine.dispose()
    assert "interaction_records" not in tables
