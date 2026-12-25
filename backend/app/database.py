"""Connect to PostgreSQL and create the tables."""

import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import Engine, create_engine

PROJECT_FOLDER = Path(__file__).resolve().parents[2]
SCHEMA_FILE = Path(__file__).with_name("schema.sql")


def connect(setting: str = "DATABASE_URL") -> Engine:
    """Connect using an address kept in .env, so no password is in the code."""
    load_dotenv(PROJECT_FOLDER / ".env")
    url = os.environ.get(setting)
    if not url:
        raise RuntimeError(
            f"{setting} is not set. Run this first: python backend/setup_database.py"
        )
    return create_engine(url)


def create_tables(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.exec_driver_sql(SCHEMA_FILE.read_text(encoding="utf-8"))
