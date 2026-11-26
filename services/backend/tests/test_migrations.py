"""The Alembic migration must produce exactly the schema the models describe."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect

from app.core.config import get_settings
from app.models import Base

BACKEND = Path(__file__).resolve().parents[1]


def _config(url: str) -> Config:
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    config.cmd_opts = type("Options", (), {"x": [f"url={url}"]})()
    return config


def test_upgrade_matches_models_and_downgrade_removes_everything(tmp_path: Path) -> None:
    if not get_settings().is_sqlite:
        pytest.skip("covered by test_postgres_migration on PostgreSQL")
    url = f"sqlite:///{(tmp_path / 'migrated.sqlite3').as_posix()}"
    config = _config(url)
    command.upgrade(config, "head")

    engine = create_engine(url)
    with engine.connect() as connection:
        tables = set(inspect(connection).get_table_names())
        assert tables == set(Base.metadata.tables) | {"alembic_version"}
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        assert compare_metadata(context, Base.metadata) == []

    command.downgrade(config, "base")
    with engine.connect() as connection:
        assert set(inspect(connection).get_table_names()) == {"alembic_version"}
    engine.dispose()


def test_postgres_migration_and_append_only_triggers() -> None:
    """Runs only when the suite is pointed at PostgreSQL."""
    settings = get_settings()
    if settings.is_sqlite:
        pytest.skip("requires SECUREC_TEST_DATABASE_URL pointing at PostgreSQL")
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    engine = create_engine(settings.database_url)
    Base.metadata.drop_all(engine)
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
    config = _config(settings.database_url)
    command.upgrade(config, "head")
    try:
        with engine.connect() as connection:
            context = MigrationContext.configure(connection, opts={"compare_type": True})
            assert compare_metadata(context, Base.metadata) == []
        with engine.begin() as connection:
            connection.execute(text("INSERT INTO audit_logs (occurred_at, actor_roles, action, object_type, object_id, ip_address, details) "
                                    "VALUES (now(), 'system', 'test', '', '', '', '{}')"))
        for statement in ("UPDATE audit_logs SET action = 'tampered'", "DELETE FROM audit_logs"):
            with pytest.raises(DBAPIError, match="append-only"):
                with engine.begin() as connection:
                    connection.execute(text(statement))
    finally:
        command.downgrade(config, "base")
        with engine.begin() as connection:
            connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
        Base.metadata.create_all(engine)
        engine.dispose()
