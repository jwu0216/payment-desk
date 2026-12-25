"""Accept money that leaves the account, such as bank charges.

A negative amount on the bank statement is money going out. It is stored, so the
totals agree with the statement, but it can never pay a bill. The view from 0004
gives these lines the result 'money_out'.
"""

from alembic import op

revision = "0005"
down_revision = "0004"

UPGRADE = """
ALTER TABLE bank_lines DROP CONSTRAINT bank_lines_amount_cents_check;
ALTER TABLE bank_lines ADD CONSTRAINT bank_lines_amount_cents_check CHECK (amount_cents <> 0);

CREATE OR REPLACE VIEW record_results AS
WITH records AS (
    -- Both sides in one list. An id alone isn't unique here: side + id is.
    SELECT 'company' AS side, id, payment_id AS record_id, reference,
           customer_id AS details, amount_cents, date
    FROM ledger_payments
    UNION ALL
    SELECT 'bank', id, bank_id, reference, description, amount_cents, date
    FROM bank_lines
),
confirmed_repeats AS (
    -- Matches where a person agreed that one payment was recorded twice.
    SELECT m.id AS match_id,
           min(i.ledger_payment_id) AS kept_payment_id,
           count(i.bank_line_id) > 0 AS money_arrived
    FROM matches AS m
    JOIN match_items AS i ON i.match_id = m.id
    WHERE m.rule = 'recorded_twice' AND m.status = 'approved'
    GROUP BY m.id
),
active_matches AS (
    -- A rejected match no longer counts, so a record has at most one here.
    SELECT CASE WHEN i.bank_line_id IS NULL THEN 'company' ELSE 'bank' END AS side,
           COALESCE(i.ledger_payment_id, i.bank_line_id) AS id,
           m.id AS match_id, m.rule, m.status,
           COALESCE(i.ledger_payment_id <> r.kept_payment_id, false) AS is_duplicate
    FROM match_items AS i
    JOIN matches AS m ON m.id = i.match_id
    LEFT JOIN confirmed_repeats AS r ON r.match_id = m.id
    WHERE m.status <> 'rejected'
      AND (r.money_arrived IS NOT false OR i.ledger_payment_id <> r.kept_payment_id)
),
own_cases AS (
    -- Cases about one record without a match.
    SELECT CASE WHEN bank_line_id IS NULL THEN 'company' ELSE 'bank' END AS side,
           COALESCE(ledger_payment_id, bank_line_id) AS id,
           bool_or(status = 'open') AS has_open
    FROM cases
    WHERE match_id IS NULL
    GROUP BY 1, 2
),
decisions AS (
    -- DISTINCT ON keeps the first row for each record: the newest decision.
    SELECT DISTINCT ON (side, id) side, id, case_id, action, actor, note, created_at
    FROM (
        SELECT CASE WHEN r.bank_line_id IS NULL THEN 'company' ELSE 'bank' END AS side,
               COALESCE(r.ledger_payment_id, r.bank_line_id) AS id,
               e.id AS event_id, e.case_id, e.action, e.actor, e.note, e.created_at
        FROM case_records AS r
        JOIN case_events AS e ON e.case_id = r.case_id
        WHERE e.action IN ('approve', 'reject', 'resolve', 'link')
    ) AS every_decision
    ORDER BY side, id, event_id DESC
)
SELECT r.side, r.record_id, r.reference, r.details, r.amount_cents, r.date,
       CASE
           -- Money going out can't pay a bill. It only waits if a person must look.
           WHEN r.side = 'bank' AND r.amount_cents < 0
               THEN CASE WHEN c.has_open THEN 'waiting' ELSE 'money_out' END
           WHEN m.is_duplicate THEN 'duplicate'
           -- A person may have confirmed it in a spot check. It is still automatic.
           WHEN m.status = 'automatic' OR (m.status = 'approved' AND m.rule = 'exact_match')
               THEN 'automatic'
           WHEN m.status = 'approved' THEN 'reviewed'
           WHEN m.match_id IS NULL AND c.has_open = false THEN 'closed'
           ELSE 'waiting'
       END AS result,
       m.match_id, m.rule,
       d.case_id, d.action AS decision, d.actor AS decided_by, d.note,
       d.created_at AS decided_at
FROM records AS r
LEFT JOIN active_matches AS m USING (side, id)
LEFT JOIN own_cases AS c USING (side, id)
LEFT JOIN decisions AS d USING (side, id);
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    raise NotImplementedError("Fix mistakes with a new migration.")
