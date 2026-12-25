"""Import a file from the command line:

    python backend/import_file.py company sample_data/company_records.csv
    python backend/import_file.py bank sample_data/bank_statement.csv
"""

import argparse
import sys
from pathlib import Path

from app.database import connect, create_tables
from app.importer import import_file

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Import one CSV or Excel file.")
    parser.add_argument("kind", choices=["company", "bank"])
    parser.add_argument("file", type=Path)
    arguments = parser.parse_args()
    if not arguments.file.is_file():
        sys.exit(f"There is no file at {arguments.file}")

    engine = connect()
    create_tables(engine)
    result = import_file(
        engine, arguments.file.name, arguments.file.read_bytes(), arguments.kind
    )
    if result.status == "loaded":
        print(f"Loaded {result.row_count} rows (import {result.import_id}).")
    else:
        print(f"Nothing was loaded. Problems found: {len(result.errors)}")
        for error in result.errors:
            place = f"Row {error.row_number}" if error.row_number else "File"
            if error.column:
                place += f", {error.column}"
            print(f"  {place}: {error.problem}")
        sys.exit(1)
