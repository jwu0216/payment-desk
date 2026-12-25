"""Checks that updating the tables never loses data."""

from sqlalchemy import inspect, text

from app.database import update_tables
from app.importer import import_file

FILE = b"payment_id,reference,customer_id,amount,date\nP1,INV-1,C1,10.00,2026-09-01\n"


def payment_ids(engine):
    with engine.connect() as connection:
        return list(connection.execute(text("SELECT payment_id FROM ledger_payments")).scalars())


def test_new_database_gets_every_table(engine):
    assert set(inspect(engine).get_table_names()) == {
        "alembic_version",
        "imports",
        "import_errors",
        "ledger_payments",
        "bank_lines",
        "matches",
        "match_items",
        "cases",
        "case_events",
    }


def test_updating_twice_changes_nothing(engine):
    import_file(engine, "records.csv", FILE, "company")
    update_tables(engine)
    assert payment_ids(engine) == ["P1"]


def test_database_from_before_migrations_keeps_its_data(engine):
    """Alembic doesn't know this database, but its tables already exist."""
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    update_tables(engine, "0001")
    import_file(engine, "records.csv", FILE, "company")
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE alembic_version"))

    update_tables(engine)
    assert payment_ids(engine) == ["P1"]
