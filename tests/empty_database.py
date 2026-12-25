"""Empty the test database. Used by the Python tests and the browser test."""

from sqlalchemy import Engine, text

from app.database import connect, update_tables


def connect_to_empty_test_database() -> Engine:
    engine = connect("TEST_DATABASE_URL")
    # These lines delete everything, so refuse to touch any other database.
    assert engine.url.database.endswith("_test")
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    update_tables(engine)
    return engine
