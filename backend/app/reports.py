"""The results: a short summary for the screen, and everything for Excel."""

import io
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from sqlalchemy import Connection, Engine, text

from app.cases import CASE_AMOUNT

COUNT_RESULTS = text("""
    SELECT side, result, count(*) AS records, sum(amount_cents)::BIGINT AS amount_cents
    FROM record_results
    GROUP BY side, result
    ORDER BY side DESC, result
""")

# The inner query finds the amount of each case once. Joining and adding up in
# one step would count a split payment twice, because it has two bank lines.
COUNT_OPEN_CASES = text(f"""
    SELECT type, count(*) AS cases, sum(amount_cents)::BIGINT AS amount_cents,
           min(date) AS oldest
    FROM (
        SELECT c.id, c.type,
               {CASE_AMOUNT} AS amount_cents,
               COALESCE(min(p.date), min(b.date)) AS date
        FROM cases AS c
        JOIN case_records AS r ON r.case_id = c.id
        LEFT JOIN ledger_payments AS p ON p.id = r.ledger_payment_id
        LEFT JOIN bank_lines AS b ON b.id = r.bank_line_id
        WHERE c.status = 'open'
        GROUP BY c.id
    ) AS open_cases
    GROUP BY type
    ORDER BY cases DESC, type
""")

COUNT_SPOT_CHECKS = text("""
    SELECT count(*) FILTER (WHERE c.status = 'closed') AS checked,
           count(*) FILTER (WHERE m.status = 'rejected') AS wrong,
           count(*) FILTER (WHERE c.status = 'open') AS waiting
    FROM cases AS c
    JOIN matches AS m ON m.id = c.match_id
    WHERE c.type = 'spot_check'
""")

ALL_RECORDS = text("""
    SELECT record_id, reference, details, amount_cents, date, result, rule, match_id,
           case_id, decision, decided_by, note, decided_at
    FROM record_results
    WHERE side = :side
    ORDER BY date, record_id
""")

RESULT_NAMES = {
    "automatic": "Matched automatically",
    "reviewed": "Matched by a person",
    "duplicate": "Recorded twice",
    "money_out": "Money going out",
    "closed": "Closed without a match",
    "waiting": "Waiting",
}


def get_summary(engine: Engine) -> dict:
    with _one_moment(engine) as connection:
        return _summary(connection)


def make_export(engine: Engine) -> bytes:
    """Return an Excel file with the summary and every record on both sides."""
    with _one_moment(engine) as connection:
        summary = _summary(connection)
        sides = {
            side: connection.execute(ALL_RECORDS, {"side": side}).all()
            for side in ("company", "bank")
        }

    workbook = Workbook()
    _write_sheet(
        workbook.active,
        "Summary",
        ["Side", "Result", "Records", "Amount (CAD)"],
        [
            [row["side"].capitalize(), RESULT_NAMES[row["result"]], row["records"],
             _dollars(row["amount_cents"])]
            for row in summary["results"]
        ],
    )  # fmt: skip
    for side, title, id_name, details in (
        ("company", "Company records", "Payment ID", "Customer ID"),
        ("bank", "Bank statement", "Bank ID", "Description"),
    ):
        _write_sheet(
            workbook.create_sheet(),
            title,
            [id_name, "Reference", details, "Amount (CAD)", "Date", "Result", "Rule", "Match",
             "Case", "Last decision", "Decided by", "Note", "Decided on"],
            [
                [r.record_id, r.reference, r.details, _dollars(r.amount_cents), r.date,
                 RESULT_NAMES[r.result], r.rule, r.match_id, r.case_id, r.decision,
                 r.decided_by, r.note, r.decided_at and r.decided_at.date()]
                for r in sides[side]
            ],
        )  # fmt: skip
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _one_moment(engine: Engine):
    """Every query sees the data as it was at one moment.

    Otherwise a decision made between two queries could give a summary that
    doesn't add up to the records below it.
    """
    return engine.connect().execution_options(isolation_level="REPEATABLE READ")


def _summary(connection: Connection) -> dict:
    return {
        "results": [dict(row) for row in connection.execute(COUNT_RESULTS).mappings()],
        "open_cases": [dict(row) for row in connection.execute(COUNT_OPEN_CASES).mappings()],
        "spot_checks": dict(connection.execute(COUNT_SPOT_CHECKS).mappings().one()),
    }


def _dollars(cents: int) -> Decimal:
    """Exact dollars for Excel. Only for showing: the app counts in cents."""
    return Decimal(cents) / 100


def _write_sheet(sheet, title: str, header: list[str], rows: list[list]) -> None:
    sheet.title = title
    sheet.append(header)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for row_number, row in enumerate(rows, start=2):
        for column, value in enumerate(row, start=1):
            cell = sheet.cell(row_number, column)
            if isinstance(value, str):
                cell.value = ILLEGAL_CHARACTERS_RE.sub("", value)
                # Text such as "=1+1" came from a file or a person. Excel must
                # show it, never run it as a formula.
                cell.data_type = "s"
            else:
                cell.value = value
            if isinstance(value, Decimal):
                cell.number_format = "#,##0.00"
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for column, name in enumerate(header, start=1):
        longest = max([len(name), *(len(str(row[column - 1] or "")) for row in rows)])
        sheet.column_dimensions[get_column_letter(column)].width = min(longest + 3, 50)
