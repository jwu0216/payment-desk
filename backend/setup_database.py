"""Prepare PostgreSQL for this project. Run once:

    python backend/setup_database.py

It asks for the password you chose when installing PostgreSQL. That password
is used once and never saved. The app gets its own account, which can only
work with its own two databases, so a mistake in the app can't harm others.
"""

import argparse
import getpass
import secrets
import sys

import psycopg
from psycopg import sql

from app.database import PROJECT_FOLDER, connect, update_tables

ACCOUNT = "payment_desk"
DATABASES = {
    "DATABASE_URL": "payment_desk",
    "TEST_DATABASE_URL": "payment_desk_test",  # tests empty this one every time
}


def set_up(port: int) -> None:
    env_file = PROJECT_FOLDER / ".env"
    if env_file.exists():
        sys.exit(".env already exists, so the database is already set up.")

    admin_password = getpass.getpass("PostgreSQL password (nothing appears while you type): ")
    app_password = secrets.token_urlsafe(24)
    try:
        # autocommit: PostgreSQL can't create a database inside a transaction.
        admin = psycopg.connect(
            host="localhost",
            port=port,
            user="postgres",
            dbname="postgres",
            password=admin_password,
            autocommit=True,
        )
    except psycopg.OperationalError as error:
        sys.exit(f"Could not connect to PostgreSQL. {error}")

    with admin:
        exists = admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [ACCOUNT]).fetchone()
        action = "ALTER" if exists else "CREATE"
        admin.execute(
            sql.SQL(action + " ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(ACCOUNT), sql.Literal(app_password)
            )
        )
        for name in DATABASES.values():
            exists = admin.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s", [name]
            ).fetchone()
            if not exists:
                admin.execute(
                    sql.SQL("CREATE DATABASE {} OWNER {}").format(
                        sql.Identifier(name), sql.Identifier(ACCOUNT)
                    )
                )

    env_file.write_text(
        "".join(
            f"{setting}=postgresql+psycopg://{ACCOUNT}:{app_password}@localhost:{port}/{name}\n"
            for setting, name in DATABASES.items()
        ),
        encoding="utf-8",
    )
    update_tables(connect())
    print("Done. The databases are ready and the app's settings are in .env.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Prepare PostgreSQL.")
    parser.add_argument("--port", type=int, default=5432)
    set_up(parser.parse_args().port)
