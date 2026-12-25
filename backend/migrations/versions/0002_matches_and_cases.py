"""Tables for matches, cases and the history of every case."""

from alembic import op

revision = "0002"
down_revision = "0001"

UPGRADE = """
-- What a rule found, and what became of it.
CREATE TABLE matches (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    rule       TEXT NOT NULL,
    reason     TEXT NOT NULL,
    status     TEXT NOT NULL
               CHECK (status IN ('automatic', 'suggested', 'approved', 'rejected')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- One row for every record in a match. A payment that arrived in two parts has
-- three rows: one company record and two bank lines.
CREATE TABLE match_items (
    id                BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    match_id          BIGINT NOT NULL REFERENCES matches (id),
    ledger_payment_id BIGINT REFERENCES ledger_payments (id),
    bank_line_id      BIGINT REFERENCES bank_lines (id),
    CHECK (num_nonnulls(ledger_payment_id, bank_line_id) = 1),
    UNIQUE (match_id, ledger_payment_id),
    UNIQUE (match_id, bank_line_id)
);
CREATE INDEX match_items_payment ON match_items (ledger_payment_id);
CREATE INDEX match_items_bank_line ON match_items (bank_line_id);

-- Something a person must look at: a match, or one record without a match.
CREATE TABLE cases (
    id                BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    type              TEXT NOT NULL,
    status            TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    match_id          BIGINT UNIQUE REFERENCES matches (id),
    ledger_payment_id BIGINT REFERENCES ledger_payments (id),
    bank_line_id      BIGINT REFERENCES bank_lines (id),
    opened_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (num_nonnulls(match_id, ledger_payment_id, bank_line_id) = 1)
);
CREATE INDEX cases_queue ON cases (status, type);

-- A record can't be waiting in the queue twice.
CREATE UNIQUE INDEX cases_one_open_per_payment
    ON cases (ledger_payment_id) WHERE status = 'open';
CREATE UNIQUE INDEX cases_one_open_per_bank_line
    ON cases (bank_line_id) WHERE status = 'open';

-- The history: who did what, when and why.
CREATE TABLE case_events (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    case_id    BIGINT NOT NULL REFERENCES cases (id),
    action     TEXT NOT NULL,
    old_status TEXT,  -- empty when the case is opened
    new_status TEXT NOT NULL,
    actor      TEXT NOT NULL,  -- a person's name, or 'system'
    note       TEXT NOT NULL CHECK (note <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX case_events_case ON case_events (case_id);

-- History can only grow. The database itself refuses to change or delete it.
CREATE FUNCTION refuse_history_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Case history can only be added to.';
END
$$;
CREATE TRIGGER case_events_only_grow
    BEFORE UPDATE OR DELETE ON case_events
    FOR EACH ROW EXECUTE FUNCTION refuse_history_change();

-- Every record that belongs to a case, whether through a match or directly.
CREATE VIEW case_records AS
SELECT c.id AS case_id,
       COALESCE(c.ledger_payment_id, i.ledger_payment_id) AS ledger_payment_id,
       COALESCE(c.bank_line_id, i.bank_line_id) AS bank_line_id
FROM cases AS c
LEFT JOIN match_items AS i ON i.match_id = c.match_id;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    raise NotImplementedError("Undoing this would delete decisions and their history.")
