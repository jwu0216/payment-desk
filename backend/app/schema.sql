-- Tables for importing files. Tables for matches and cases come later.
-- "IF NOT EXISTS" makes this file safe to run more than once.

-- One row for every upload, including the refused ones.
CREATE TABLE IF NOT EXISTS imports (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind        TEXT NOT NULL CHECK (kind IN ('company', 'bank')),
    file_name   TEXT NOT NULL,
    file_hash   TEXT NOT NULL,  -- a fingerprint of the file's contents
    status      TEXT NOT NULL CHECK (status IN ('loaded', 'refused')),
    row_count   INTEGER NOT NULL CHECK (row_count >= 0),
    imported_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- The same file can be refused many times but loaded only once.
CREATE UNIQUE INDEX IF NOT EXISTS imports_loaded_once
    ON imports (kind, file_hash) WHERE status = 'loaded';

CREATE TABLE IF NOT EXISTS import_errors (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    import_id   BIGINT NOT NULL REFERENCES imports (id),
    row_number  INTEGER,        -- empty when the problem is the whole file
    column_name TEXT,           -- empty when the problem is the whole row
    problem     TEXT NOT NULL
);

-- Company records.
CREATE TABLE IF NOT EXISTS ledger_payments (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    import_id    BIGINT NOT NULL REFERENCES imports (id),
    payment_id   TEXT NOT NULL UNIQUE,
    reference    TEXT NOT NULL,  -- not unique: a payment may be recorded twice
    customer_id  TEXT NOT NULL,
    amount_cents BIGINT NOT NULL CHECK (amount_cents > 0),
    date         DATE NOT NULL
);

-- Bank statement lines.
CREATE TABLE IF NOT EXISTS bank_lines (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    import_id    BIGINT NOT NULL REFERENCES imports (id),
    bank_id      TEXT NOT NULL UNIQUE,
    reference    TEXT NOT NULL,  -- '' when the bank gave no reference
    amount_cents BIGINT NOT NULL CHECK (amount_cents > 0),
    date         DATE NOT NULL,
    description  TEXT NOT NULL
);
