"""Connect to PostgreSQL and keep its tables up to date."""

import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from dotenv import load_dotenv
from sqlalchemy import Engine, create_engine

PROJECT_FOLDER = Path(__file__).resolve().parents[2]


def connect(setting: str = "DATABASE_URL") -> Engine:
    """Connect using an address kept in .env, so no password is in the code."""
    load_dotenv(PROJECT_FOLDER / ".env")
    url = os.environ.get(setting)
    if not url:
        raise RuntimeError(
            f"{setting} is not set. Run this first: python backend/setup_database.py"
        )
    # pool_pre_ping replaces a connection that broke, such as after a restart.
    return create_engine(url, pool_pre_ping=True)


def update_tables(engine: Engine, version: str = "head") -> None:
    """Run every migration this database has not had yet. "head" means the newest."""
    config = Config(PROJECT_FOLDER / "alembic.ini")
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, version)
