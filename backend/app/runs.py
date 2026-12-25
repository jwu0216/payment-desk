"""Run the matching rules on the database and save what they find."""

import random
from collections import Counter

from sqlalchemy import Connection, Engine, text

from app.cases import SYSTEM, close_case, lock_queue, open_case
from app.matching import BankLine, Match, Payment, run_rules

# The share of automatic matches that a person checks anyway. With real data
# there is no answer key, so this is how a rule that goes wrong gets noticed.
SPOT_CHECK_SHARE = 0.05

# Records still waiting for an answer. A record that was ever part of a match is
# left out, even if the match was rejected: a person has already looked at it,
# so the rules must not suggest the same thing again.
FIND_PAYMENTS = text("""
    SELECT p.id, p.payment_id, p.reference, p.amount_cents, p.date
    FROM ledger_payments AS p
    WHERE NOT EXISTS (SELECT 1 FROM match_items WHERE ledger_payment_id = p.id)
      AND NOT EXISTS (
          SELECT 1 FROM cases WHERE ledger_payment_id = p.id AND status = 'closed'
      )
    ORDER BY p.id
""")

FIND_BANK_LINES = text("""
    SELECT b.id, b.bank_id, b.reference, b.amount_cents, b.date
    FROM bank_lines AS b
    WHERE NOT EXISTS (SELECT 1 FROM match_items WHERE bank_line_id = b.id)
      AND NOT EXISTS (
          SELECT 1 FROM cases WHERE bank_line_id = b.id AND status = 'closed'
      )
    ORDER BY b.id
""")

# Cases left open by an earlier run because no match was found at the time.
FIND_WAITING_CASES = text("""
    SELECT id, ledger_payment_id, bank_line_id
    FROM cases
    WHERE status = 'open' AND match_id IS NULL
""")

ADD_MATCH = text("""
    INSERT INTO matches (rule, reason, status)
    VALUES (:rule, :reason, :status)
    RETURNING id
""")

ADD_MATCH_ITEM = text("""
    INSERT INTO match_items (match_id, ledger_payment_id, bank_line_id)
    VALUES (:match_id, :ledger_payment_id, :bank_line_id)
""")


class NothingToMatch(Exception):
    """Only one of the two files has been imported."""


def run_matching(engine: Engine, spot_check_share: float = SPOT_CHECK_SHARE) -> dict:
    """Match every waiting record and open a case for whatever needs a person.

    It is safe to run again, for example after importing another month.
    """
    with engine.begin() as connection:
        lock_queue(connection)
        _check_both_files(connection)

        payment_rows = connection.execute(FIND_PAYMENTS).all()
        bank_rows = connection.execute(FIND_BANK_LINES).all()
        payment_keys = {row.payment_id: row.id for row in payment_rows}
        bank_keys = {row.bank_id: row.id for row in bank_rows}

        matches, payments_left, lines_left = run_rules(
            [Payment(r.payment_id, r.reference, r.amount_cents, r.date) for r in payment_rows],
            [BankLine(r.bank_id, r.reference, r.amount_cents, r.date) for r in bank_rows],
        )

        waiting_payments, waiting_lines = {}, {}
        for row in connection.execute(FIND_WAITING_CASES):
            if row.ledger_payment_id is not None:
                waiting_payments[row.ledger_payment_id] = row.id
            else:
                waiting_lines[row.bank_line_id] = row.id

        counts = Counter()
        for match in matches:
            payment_ids = [payment_keys[p.payment_id] for p in match.payments]
            line_ids = [bank_keys[b.bank_id] for b in match.bank_lines]
            match_id = _save_match(connection, match, payment_ids, line_ids)

            # These records had no match before. Now they do.
            answered = [waiting_payments[i] for i in payment_ids if i in waiting_payments]
            answered += [waiting_lines[i] for i in line_ids if i in waiting_lines]
            for case_id in answered:
                close_case(connection, case_id, "matched", SYSTEM, match.reason)

            if not match.automatic:
                open_case(connection, match.rule, match.reason, match_id=match_id)
                counts["suggested"] += 1
            else:
                counts["automatic"] += 1
                if random.random() < spot_check_share:
                    note = f"Chosen at random for a check. {match.reason}"
                    open_case(connection, "spot_check", note, match_id=match_id)
                    counts["spot_checks"] += 1

        for payment in payments_left:
            key = payment_keys[payment.payment_id]
            if key not in waiting_payments:
                note = "No rule found a bank line for this payment."
                open_case(connection, "unmatched_payment", note, ledger_payment_id=key)
                counts["unmatched_payments"] += 1
        for line in lines_left:
            key = bank_keys[line.bank_id]
            if key not in waiting_lines:
                note = "No rule found a company record for this bank line."
                open_case(connection, "unmatched_bank_line", note, bank_line_id=key)
                counts["unmatched_bank_lines"] += 1

    names = ("automatic", "spot_checks", "suggested", "unmatched_payments", "unmatched_bank_lines")
    return {name: counts[name] for name in names}


def _check_both_files(connection: Connection) -> None:
    """With one file missing, every record would wrongly look unmatched."""
    both = connection.execute(
        text("""
            SELECT EXISTS (SELECT 1 FROM ledger_payments)
               AND EXISTS (SELECT 1 FROM bank_lines)
        """)
    ).scalar_one()
    if not both:
        raise NothingToMatch("Import the company records and the bank statement first.")


def _save_match(
    connection: Connection, match: Match, payment_ids: list[int], line_ids: list[int]
) -> int:
    match_id = connection.execute(
        ADD_MATCH,
        {
            "rule": match.rule,
            "reason": match.reason,
            "status": "automatic" if match.automatic else "suggested",
        },
    ).scalar_one()
    items = [{"ledger_payment_id": i, "bank_line_id": None} for i in payment_ids]
    items += [{"ledger_payment_id": None, "bank_line_id": i} for i in line_ids]
    connection.execute(ADD_MATCH_ITEM, [{"match_id": match_id, **item} for item in items])
    return match_id
