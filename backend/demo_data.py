"""Load the sample month for the demo, now or every night.

    python backend/demo_data.py now
    python backend/demo_data.py nightly

This is a separate program with its own database account, the owner of the
tables. The web app never gets that account. Case history can't be deleted, not
even here: the reset throws all the tables away and builds them again, which
only their owner can do. It erases everything in OWNER_DATABASE_URL.
"""

import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

RESET_HOUR = 8  # UTC, which is 3 or 4 in the morning in Toronto

# All that the web app may do in the demo. It can't change past decisions, load
# files or change tables, even if someone finds a hole in the app.
PERMISSIONS = """
    GRANT USAGE ON SCHEMA public TO {account};
    GRANT SELECT ON ALL TABLES IN SCHEMA public TO {account};
    GRANT INSERT ON matches, match_items, cases, case_events TO {account};
    GRANT UPDATE (status) ON matches, cases TO {account};
"""


class OneTransaction:
    """Lets functions that expect an engine all work in the same transaction."""

    def __init__(self, connection):
        self.connection = connection

    @contextmanager
    def begin(self):
        with self.connection.begin_nested():
            yield self.connection


def restore_sample(owner, account: str | None = None) -> None:
    """Replace everything with the sample month, matched and ready to review.

    It is one transaction. A visitor's request waits the second or two until the
    new data is complete, and if anything fails the old data stays.
    """
    import random

    from sqlalchemy import text

    from app.database import PROJECT_FOLDER, update_tables
    from app.importer import import_file
    from app.runs import run_matching

    with owner.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
        together = OneTransaction(connection)
        update_tables(together)
        for kind, name in (("company", "company_records.csv"), ("bank", "bank_statement.csv")):
            content = (PROJECT_FOLDER / "sample_data" / name).read_bytes()
            result = import_file(together, name, content, kind)
            if result.status != "loaded":
                raise RuntimeError(f"{name} could not be loaded: {result.errors[:3]}")
        random.seed(1)  # the same spot checks every day
        run_matching(together)
        if account is not None:
            quoted = connection.dialect.identifier_preparer.quote(account)
            connection.execute(text(PERMISSIONS.format(account=quoted)))


def create_account(owner, name: str, password: str) -> None:
    """Create the web app's account, or give it the current password."""
    from psycopg import sql

    with owner.begin() as connection:
        cursor = connection.connection.cursor()
        cursor.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [name])
        action = "ALTER" if cursor.fetchone() else "CREATE"
        cursor.execute(
            sql.SQL(action + " ROLE {} LOGIN NOSUPERUSER PASSWORD {}").format(
                sql.Identifier(name), sql.Literal(password)
            )
        )
        # One slow request shouldn't keep a small server busy.
        cursor.execute(
            sql.SQL("ALTER ROLE {} SET statement_timeout = '10s'").format(sql.Identifier(name))
        )


def reset_now() -> None:
    from app import demo
    from app.database import connect

    if not demo.is_on():
        sys.exit('This erases the database, so it only runs when DEMO_MODE is "on".')
    owner, visitor = connect("OWNER_DATABASE_URL"), connect().url
    if owner.url.username == visitor.username:
        sys.exit("The web app must not use the account that owns the tables.")
    create_account(owner, visitor.username, visitor.password)
    restore_sample(owner, visitor.username)
    print("The sample month is loaded.", flush=True)


def seconds_until_reset(now: datetime) -> float:
    reset = now.replace(hour=RESET_HOUR, minute=0, second=0, microsecond=0)
    if reset <= now:
        reset += timedelta(days=1)
    return (reset - now).total_seconds()


def reset_every_night() -> None:
    """Wait for the hour, then run the reset as a new process.

    The process ends afterwards and gives its memory back, so waiting all day
    costs very little.
    """
    while True:
        time.sleep(seconds_until_reset(datetime.now(UTC)))
        result = subprocess.run([sys.executable, __file__, "now"])
        if result.returncode != 0:
            print("The reset failed. The old data is still there.", flush=True)


if __name__ == "__main__":
    commands = {"now": reset_now, "nightly": reset_every_night}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        sys.exit("Usage: python backend/demo_data.py now|nightly")
    commands[sys.argv[1]]()
