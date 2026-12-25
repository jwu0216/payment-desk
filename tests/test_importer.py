"""Checks on saving files, using the real PostgreSQL test database."""

import io
from concurrent.futures import ThreadPoolExecutor

import pytest
from openpyxl import Workbook
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app import importer
from app.importer import import_file
from generate_data import generate, write_files

HEADER = b"payment_id,reference,customer_id,amount,date\n"


@pytest.fixture
def samples(tmp_path):
    write_files(1, tmp_path)
    return tmp_path / "sample_data"


def query(engine, statement):
    with engine.connect() as connection:
        return [tuple(row) for row in connection.execute(text(statement))]


def count(engine, table):
    return query(engine, f"SELECT count(*) FROM {table}")[0][0]


def load(engine, path, kind):
    return import_file(engine, path.name, path.read_bytes(), kind)


def test_good_files_are_saved_exactly(engine, samples):
    assert load(engine, samples / "company_records.csv", "company").status == "loaded"
    assert load(engine, samples / "bank_statement.csv", "bank").status == "loaded"
    payments, bank_lines, _ = generate(1)
    assert query(
        engine,
        """
        SELECT payment_id, reference, customer_id, amount_cents, date
        FROM ledger_payments ORDER BY payment_id
    """,
    ) == [(p.payment_id, p.reference, p.customer_id, p.amount_cents, p.date) for p in payments]
    assert query(
        engine,
        """
        SELECT bank_id, reference, amount_cents, date, description
        FROM bank_lines ORDER BY bank_id
    """,
    ) == [(b.bank_id, b.reference, b.amount_cents, b.date, b.description) for b in bank_lines]
    assert query(engine, "SELECT kind, file_name, status, row_count FROM imports ORDER BY id") == [
        ("company", "company_records.csv", "loaded", 540),
        ("bank", "bank_statement.csv", "loaded", 535),
    ]


def test_broken_file_saves_its_errors_but_no_payments(engine, samples):
    result = load(engine, samples / "company_records_broken.csv", "company")
    assert result.status == "refused"
    assert count(engine, "ledger_payments") == 0
    assert query(engine, "SELECT row_number, column_name FROM import_errors ORDER BY id") == [
        (1, "customer_id"),
        (3, "date"),
        (4, "amount"),
        (5, None),
        (6, "payment_id"),
    ]


def test_same_file_twice_does_not_double_the_payments(engine, samples):
    path = samples / "company_records.csv"
    load(engine, path, "company")
    second = import_file(engine, "another name.csv", path.read_bytes(), "company")
    assert second.status == "refused"
    assert [e.problem for e in second.errors] == ["This file was already imported (import 1)."]
    assert count(engine, "ledger_payments") == 540


def test_same_file_uploaded_at_the_same_moment(engine, samples):
    content = (samples / "company_records.csv").read_bytes()
    with ThreadPoolExecutor(4) as people:
        uploads = [
            people.submit(import_file, engine, "c.csv", content, "company") for _ in range(4)
        ]
    results = [upload.result() for upload in uploads]
    assert sorted(r.status for r in results) == ["loaded", "refused", "refused", "refused"]
    for refused in (r for r in results if r.status == "refused"):
        assert "already imported" in refused.errors[0].problem
    assert count(engine, "ledger_payments") == 540


def test_new_file_with_an_old_payment_is_refused_whole(engine):
    old = HEADER + b"P1,INV-1,C1,10.00,2026-09-01\n"
    new = HEADER + b"P2,INV-2,C1,10.00,2026-09-01\nP1,INV-1,C1,10.00,2026-09-01\n"
    import_file(engine, "old.csv", old, "company")
    result = import_file(engine, "new.csv", new, "company")
    assert [(e.row_number, e.problem) for e in result.errors] == [
        (3, '"P1" is already in the database.')
    ]
    assert query(engine, "SELECT payment_id FROM ledger_payments") == [("P1",)]


def test_unreadable_file_is_recorded(engine):
    result = import_file(engine, "photo.png", b"\x89PNG", "bank")
    assert result.status == "refused"
    assert query(engine, "SELECT row_number, problem FROM import_errors") == [
        (None, "Only .csv and .xlsx files can be imported.")
    ]


def test_excel_file_can_be_saved(engine):
    workbook = Workbook()
    workbook.active.append(["bank_id", "reference", "amount", "date", "description"])
    workbook.active.append(["B1", None, 12.5, "2026-09-01", "WIRE"])
    buffer = io.BytesIO()
    workbook.save(buffer)
    import_file(engine, "bank.xlsx", buffer.getvalue(), "bank")
    assert query(engine, "SELECT reference, amount_cents FROM bank_lines") == [("", 1250)]


def test_failure_partway_leaves_nothing_behind(engine, monkeypatch):
    """The second row breaks a database rule after the first was accepted."""
    monkeypatch.setattr(importer, "_find_repeats", lambda *_: [])
    import_file(engine, "old.csv", HEADER + b"P1,INV-1,C1,10.00,2026-09-01\n", "company")
    with pytest.raises(IntegrityError):
        import_file(
            engine,
            "new.csv",
            HEADER + b"P2,INV-2,C1,10.00,2026-09-01\nP1,INV-1,C1,10.00,2026-09-01\n",
            "company",
        )
    assert count(engine, "ledger_payments") == 1
    assert count(engine, "imports") == 1


@pytest.mark.parametrize("cents", [0, -100])
def test_database_itself_refuses_a_bad_amount(engine, cents):
    import_file(engine, "old.csv", HEADER + b"P1,INV-1,C1,10.00,2026-09-01\n", "company")
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            text("UPDATE ledger_payments SET amount_cents = :cents"), {"cents": cents}
        )


def test_bank_line_of_zero_is_refused_by_the_database(engine):
    bank = b"bank_id,reference,amount,date,description\nB1,,-20.00,2026-09-01,FEE\n"
    assert import_file(engine, "b.csv", bank, "bank").status == "loaded"
    assert query(engine, "SELECT amount_cents FROM bank_lines") == [(-2000,)]
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text("UPDATE bank_lines SET amount_cents = 0"))
