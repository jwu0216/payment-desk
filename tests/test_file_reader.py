"""Checks on reading files and reporting bad rows. No database needed."""

import io
from datetime import date, datetime

import pytest
from openpyxl import Workbook

from app.file_reader import FileUnreadable, parse_amount, parse_date, read_file
from generate_data import generate, write_files

HEADER = "payment_id,reference,customer_id,amount,date\n"
GOOD_ROW = "P1,INV-1,C1,10.00,2026-09-01\n"


def read_company(text):
    return read_file("records.csv", text.encode("utf-8"), "company")


def problems(result):
    return [(e.row_number, e.column) for e in result.errors]


def excel_bytes(rows):
    workbook = Workbook()
    for row in rows:
        workbook.active.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


# --- The generated files ---


def test_good_files_give_back_exactly_what_was_generated(tmp_path):
    write_files(1, tmp_path)
    payments, bank_lines, _ = generate(1)
    folder = tmp_path / "sample_data"

    name = "company_records.csv"
    company = read_file(name, (folder / name).read_bytes(), "company")
    assert company.errors == []
    assert company.rows == [vars(p) for p in payments]

    name = "bank_statement.csv"
    bank = read_file(name, (folder / name).read_bytes(), "bank")
    assert bank.errors == []
    assert bank.rows == [vars(b) for b in bank_lines]


def test_broken_file_reports_every_problem(tmp_path):
    write_files(1, tmp_path)
    name = "company_records_broken.csv"
    content = (tmp_path / "sample_data" / name).read_bytes()
    result = read_file(name, content, "company")
    assert [(e.row_number, e.column, e.problem) for e in result.errors] == [
        (1, "customer_id", "This column is missing."),
        (3, "date", '"31/02/2026" is not a valid date. Use YYYY-MM-DD, for example 2026-09-30.'),
        (4, "amount", '"1,2OO.00" is not a valid amount. Use digits only, for example 1200.00.'),
        (5, None, "The row is empty."),
        (6, "payment_id", '"P0001" was already used in row 2.'),
    ]
    assert result.row_count == 6
    assert result.rows == []


# --- Amounts and dates ---


@pytest.mark.parametrize(
    "text, cents",
    [
        ("0.01", 1),
        ("5", 500),
        ("5.5", 550),
        ("1200.00", 120000),
        ("1,200.00", 120000),
        ("1,234,567.89", 123456789),
        ("999999999.99", 99999999999),
    ],
)
def test_valid_amounts(text, cents):
    assert parse_amount(text) == cents


@pytest.mark.parametrize(
    "text",
    [
        "",
        "1,2OO.00",
        "12,00.00",
        "1.234",
        "-5.00",
        "0.00",
        "$5.00",
        "1e3",
        ".50",
        "1000000000",
        "NaN",
        "\u0661",
    ],
)
def test_invalid_amounts(text):
    with pytest.raises(ValueError):
        parse_amount(text)


@pytest.mark.parametrize("text, cents", [("-20.00", -2000), ("-1,200.5", -120050), ("7", 700)])
def test_bank_amounts_can_be_negative(text, cents):
    assert parse_amount(text, negative_allowed=True) == cents


@pytest.mark.parametrize("text", ["-", "--5.00", "-0.00", "0", "(5.00)", "- 5.00"])
def test_invalid_bank_amounts(text):
    with pytest.raises(ValueError):
        parse_amount(text, negative_allowed=True)


def test_only_the_bank_file_takes_negative_amounts():
    bank = b"bank_id,reference,amount,date,description\nB1,,-20.00,2026-09-01,FEE\n"
    assert read_file("b.csv", bank, "bank").rows[0]["amount_cents"] == -2000
    company = b"payment_id,reference,customer_id,amount,date\nP1,INV-1,C1,-20.00,2026-09-01\n"
    [error] = read_file("c.csv", company, "company").errors
    assert error.column == "amount"


def test_dates():
    assert parse_date("2026-09-30") == date(2026, 9, 30)
    for text in ("2026-02-31", "31/02/2026", "03/04/2026", "20260930", "2026-9-3"):
        with pytest.raises(ValueError):
            parse_date(text)


# --- Rows and columns ---


def test_one_row_can_have_several_problems():
    result = read_company(HEADER + "P1,,C1,abc,tomorrow\n" + GOOD_ROW)
    assert problems(result) == [
        (2, "reference"),
        (2, "amount"),
        (2, "date"),
        (3, "payment_id"),
    ]


def test_blank_bank_reference_is_allowed():
    text = "bank_id,reference,amount,date,description\nB1,,10.00,2026-09-01,WIRE\n"
    result = read_file("bank.csv", text.encode(), "bank")
    assert result.errors == []
    assert result.rows[0]["reference"] == ""


def test_unquoted_comma_in_an_amount_is_explained():
    result = read_company(HEADER + "P1,INV-1,C1,1,200.00,2026-09-01\n")
    assert problems(result) == [(2, None)]


def test_empty_rows_at_the_end_are_ignored():
    result = read_company(HEADER + GOOD_ROW + ",,,,\n\n")
    assert result.errors == [] and len(result.rows) == 1


def test_wrong_file_reports_only_the_missing_columns():
    result = read_company("name,colour\nA,red\nB,blue\n")
    assert len(result.errors) == 5
    assert {e.row_number for e in result.errors} == {1}


def test_repeated_column_is_reported():
    result = read_company(
        "payment_id,reference,customer_id,amount,amount,date\nP1,INV-1,C1,10.00,20.00,2026-09-01\n"
    )
    assert problems(result) == [(1, "amount")] and result.rows == []


def test_excel_mark_at_the_start_of_a_csv_is_ignored():
    content = b"\xef\xbb\xbf" + (HEADER + GOOD_ROW).encode()
    assert read_file("records.csv", content, "company").errors == []


# --- Excel ---


def test_excel_gives_the_same_rows_as_csv():
    content = excel_bytes(
        [
            HEADER.strip().split(","),
            ["P1", "INV-1", "C1", 0.1 + 0.2, datetime(2026, 9, 1)],
            ["P2", "INV-2", "C2", 1200, "2026-09-02"],
        ]
    )
    result = read_file("records.XLSX", content, "company")
    assert result.errors == []
    assert [r["amount_cents"] for r in result.rows] == [30, 120000]
    assert [r["date"] for r in result.rows] == [date(2026, 9, 1), date(2026, 9, 2)]


@pytest.mark.parametrize(
    "name, content",
    [
        ("records.csv", b""),
        ("records.csv", HEADER.encode()),
        ("records.csv", "客户".encode("gbk")),
        ("records.csv", b"a\x00b"),
        ("records.xlsx", b"not a workbook"),
        ("records.pdf", b"%PDF"),
    ],
)
def test_unreadable_files_are_refused(name, content):
    with pytest.raises(FileUnreadable):
        read_file(name, content, "company")
