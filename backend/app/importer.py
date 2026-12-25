"""Save a checked file in the database: all of it, or none of it.

Loading only the good rows would be misleading. A payment left out because of
a typing mistake would later look as if the bank had never received it.
"""

import hashlib
from dataclasses import dataclass

from sqlalchemy import Connection, Engine, text

from app.cases import lock_queue
from app.file_reader import ID_COLUMN, FileUnreadable, ReadResult, RowError, read_file

FIND_LOADED_FILE = text("""
    SELECT id FROM imports
    WHERE kind = :kind AND file_hash = :file_hash AND status = 'loaded'
""")

# RETURNING gives back the id that the database chose for the new row.
ADD_IMPORT = text("""
    INSERT INTO imports (kind, file_name, file_hash, status, row_count)
    VALUES (:kind, :file_name, :file_hash, :status, :row_count)
    RETURNING id
""")

ADD_ERROR = text("""
    INSERT INTO import_errors (import_id, row_number, column_name, problem)
    VALUES (:import_id, :row_number, :column_name, :problem)
""")

FIND_USED_IDS = {
    "company": text("SELECT payment_id FROM ledger_payments WHERE payment_id = ANY(:ids)"),
    "bank": text("SELECT bank_id FROM bank_lines WHERE bank_id = ANY(:ids)"),
}

ADD_ROW = {
    "company": text("""
        INSERT INTO ledger_payments
            (import_id, payment_id, reference, customer_id, amount_cents, date)
        VALUES
            (:import_id, :payment_id, :reference, :customer_id, :amount_cents, :date)
    """),
    "bank": text("""
        INSERT INTO bank_lines
            (import_id, bank_id, reference, amount_cents, date, description)
        VALUES
            (:import_id, :bank_id, :reference, :amount_cents, :date, :description)
    """),
}


@dataclass
class ImportResult:
    import_id: int
    status: str  # "loaded" or "refused"
    row_count: int
    errors: list[RowError]


def import_file(engine: Engine, file_name: str, content: bytes, kind: str) -> ImportResult:
    """Check one file and save it. `kind` is "company" or "bank"."""
    file_hash = hashlib.sha256(content).hexdigest()
    try:
        result = read_file(file_name, content, kind)
    except FileUnreadable as error:
        result = ReadResult(errors=[RowError(None, None, str(error))])

    # begin() starts a transaction. If anything fails before the end of this
    # block, PostgreSQL undoes all of it, so half a file is never saved.
    with engine.begin() as connection:
        # Two uploads of the same file must take turns. Otherwise neither sees
        # the other, and the second one fails with a confusing error.
        lock_queue(connection)
        if not result.errors:
            result.errors = _find_repeats(connection, result, kind, file_hash)
        status = "refused" if result.errors else "loaded"

        import_id = connection.execute(
            ADD_IMPORT,
            {
                "kind": kind,
                "file_name": file_name,
                "file_hash": file_hash,
                "status": status,
                "row_count": result.row_count,
            },
        ).scalar_one()

        if result.errors:
            connection.execute(
                ADD_ERROR,
                [
                    {
                        "import_id": import_id,
                        "row_number": error.row_number,
                        "column_name": error.column,
                        "problem": error.problem,
                    }
                    for error in result.errors
                ],
            )
        else:
            connection.execute(
                ADD_ROW[kind], [{"import_id": import_id, **row} for row in result.rows]
            )
    return ImportResult(import_id, status, result.row_count, result.errors)


def _find_repeats(
    connection: Connection, result: ReadResult, kind: str, file_hash: str
) -> list[RowError]:
    """Look for records that an earlier import already saved."""
    earlier = connection.execute(FIND_LOADED_FILE, {"kind": kind, "file_hash": file_hash}).scalar()
    if earlier is not None:
        return [RowError(None, None, f"This file was already imported (import {earlier}).")]

    id_column = ID_COLUMN[kind]
    ids = [row[id_column] for row in result.rows]
    used = set(connection.execute(FIND_USED_IDS[kind], {"ids": ids}).scalars())
    # The file has no errors at this point, so the first row is row 2.
    return [
        RowError(number, id_column, f'"{row_id}" is already in the database.')
        for number, row_id in enumerate(ids, start=2)
        if row_id in used
    ]
