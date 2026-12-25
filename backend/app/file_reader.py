"""Read a CSV or Excel file and check every row before anything is saved.

This file knows nothing about the database. It turns a file into clean rows
plus a list of problems, so it can be tested on its own.
"""

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import PurePath

from openpyxl import load_workbook

# For each kind of file: its columns, and whether a cell may be left blank.
# A blank bank reference is allowed because it happens in real life: the line
# must still be loaded so that a person can review it.
COLUMNS = {
    "company": {
        "payment_id": False,
        "reference": False,
        "customer_id": False,
        "amount": False,
        "date": False,
    },
    "bank": {
        "bank_id": False,
        "reference": True,
        "amount": False,
        "date": False,
        "description": True,
    },
}
ID_COLUMN = {"company": "payment_id", "bank": "bank_id"}

# Digits, with optional commas in the right places and up to two decimals.
AMOUNT_PATTERN = re.compile(r"([0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.([0-9]{1,2}))?")
DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class FileUnreadable(Exception):
    """The file could not be opened at all, so there are no rows to check."""


@dataclass
class RowError:
    row_number: int | None  # as in Excel: the header is row 1. None: whole file
    column: str | None  # None when the problem is the whole row
    problem: str


@dataclass
class ReadResult:
    rows: list[dict] = field(default_factory=list)  # only rows with no problem
    errors: list[RowError] = field(default_factory=list)
    row_count: int = 0  # every row under the header, good or bad


def parse_amount(text: str, negative_allowed: bool = False) -> int:
    """Turn "1,234.5" into 123450 cents without ever using a decimal number."""
    negative = negative_allowed and text.startswith("-")
    match = AMOUNT_PATTERN.fullmatch(text[1:] if negative else text)
    if match is None:
        raise ValueError(f'"{text}" is not a valid amount. Use digits only, for example 1200.00.')
    dollars, cents = match.group(1).replace(",", ""), match.group(2) or ""
    if len(dollars) > 9:
        raise ValueError(f'"{text}" is too large.')
    total = int(dollars) * 100 + int(cents.ljust(2, "0"))
    if total == 0:
        raise ValueError(
            "The amount can't be zero." if negative_allowed else "The amount must be above zero."
        )
    return -total if negative else total


def parse_date(text: str) -> date:
    """Accept only YYYY-MM-DD, because 03/04/2026 could mean March or April."""
    problem = f'"{text}" is not a valid date. Use YYYY-MM-DD, for example 2026-09-30.'
    if DATE_PATTERN.fullmatch(text) is None:
        raise ValueError(problem)
    try:
        return date.fromisoformat(text)
    except ValueError:  # right shape but no such day, e.g. 2026-02-31
        raise ValueError(problem) from None


def read_file(file_name: str, content: bytes, kind: str) -> ReadResult:
    """Read one file. `kind` is "company" or "bank"."""
    extension = PurePath(file_name).suffix.lower()
    if extension == ".csv":
        table = _read_csv(content)
    elif extension == ".xlsx":
        table = _read_excel(content)
    else:
        raise FileUnreadable("Only .csv and .xlsx files can be imported.")

    # Excel files often end with rows that look empty, so those are ignored.
    # An empty row in the middle is still reported.
    while table and not any(table[-1]):
        table.pop()
    if not table:
        raise FileUnreadable("The file is empty.")
    if len(table) == 1:
        raise FileUnreadable("The file has a header but no rows.")
    return _check_table(table, kind)


def _read_csv(content: bytes) -> list[list[str]]:
    try:
        # "utf-8-sig" also removes the invisible mark Excel puts at the start.
        text = content.decode("utf-8-sig")
        if "\x00" in text:
            raise FileUnreadable("The file is not a valid CSV file.")
        reader = csv.reader(io.StringIO(text, newline=""))
        return [[cell.strip() for cell in row] for row in reader]
    except UnicodeDecodeError:
        raise FileUnreadable(
            'The file is not in UTF-8. In Excel, save it as "CSV UTF-8".'
        ) from None
    except csv.Error:
        raise FileUnreadable("The file is not a valid CSV file.") from None


def _read_excel(content: bytes) -> list[list[str]]:
    try:
        # data_only gives the result of a formula instead of the formula itself.
        workbook = load_workbook(io.BytesIO(content), data_only=True)
        sheet = workbook.worksheets[0]
        return [[_cell_to_text(c) for c in row] for row in sheet.values]
    except Exception:  # a damaged file can fail in many different ways
        raise FileUnreadable("The file is not a valid Excel file.") from None


def _cell_to_text(value) -> str:
    """Turn an Excel cell into the text a CSV file would have held."""
    if value is None:
        return ""
    if isinstance(value, float):
        # Excel itself keeps 15 digits. This turns 0.30000000000000004 into 0.3.
        return f"{value:.15g}"
    if isinstance(value, datetime) and value.time() == datetime.min.time():
        return value.date().isoformat()
    return str(value).strip()


def _check_table(table: list[list[str]], kind: str) -> ReadResult:
    header = [name.lower() for name in table[0]]
    result = ReadResult(row_count=len(table) - 1)

    for column in COLUMNS[kind]:
        if column not in header:
            result.errors.append(RowError(1, column, "This column is missing."))
        elif header.count(column) > 1:
            result.errors.append(RowError(1, column, "This column appears twice."))
    header_is_good = not result.errors
    present = [column for column in COLUMNS[kind] if column in header]
    if not present:
        return result  # probably the wrong file; checking rows would only add noise

    first_row_with_id: dict[str, int] = {}
    for row_number, cells in enumerate(table[1:], start=2):
        if not any(cells):
            result.errors.append(RowError(row_number, None, "The row is empty."))
            continue
        if any(cells[len(header) :]):
            result.errors.append(
                RowError(
                    row_number,
                    None,
                    "The row has more cells than the header. "
                    "An amount with a comma needs quotation marks in a CSV file.",
                )
            )
            continue

        cells = cells + [""] * (len(header) - len(cells))
        text = {column: cells[header.index(column)] for column in present}
        row, errors = _check_row(text, kind, row_number)

        row_id = text.get(ID_COLUMN[kind])
        if row_id:
            if row_id in first_row_with_id:
                errors.append(
                    RowError(
                        row_number,
                        ID_COLUMN[kind],
                        f'"{row_id}" was already used in row {first_row_with_id[row_id]}.',
                    )
                )
            else:
                first_row_with_id[row_id] = row_number

        result.errors.extend(errors)
        if header_is_good and not errors:
            result.rows.append(row)
    return result


def _check_row(text: dict[str, str], kind: str, row_number: int) -> tuple[dict, list[RowError]]:
    row, errors = {}, []
    for column, value in text.items():
        try:
            if value == "" and not COLUMNS[kind][column]:
                raise ValueError("This cell is blank.")
            if column == "amount":
                # On a bank statement, a minus sign means money going out.
                row["amount_cents"] = parse_amount(value, negative_allowed=kind == "bank")
            elif column == "date":
                row["date"] = parse_date(value)
            else:
                row[column] = value
        except ValueError as error:
            errors.append(RowError(row_number, column, str(error)))
    return row, errors
