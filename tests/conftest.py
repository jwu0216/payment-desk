"""Shared by every test file."""

import pytest
from sqlalchemy import text

from app.database import connect, update_tables


@pytest.fixture
def engine():
    """An empty test database for every test."""
    engine = connect("TEST_DATABASE_URL")
    # These lines delete everything, so refuse to touch any other database.
    assert engine.url.database.endswith("_test")
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    update_tables(engine)
    yield engine
    engine.dispose()
