"""Alembic runs this file to find the database it should update."""

from alembic import context

from app.database import connect


def run(connection) -> None:
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


# update_tables() hands over its own connection. The alembic command doesn't,
# so then the address comes from .env.
given = context.config.attributes.get("connection")
if given is not None:
    run(given)
else:
    with connect().connect() as connection:
        run(connection)
