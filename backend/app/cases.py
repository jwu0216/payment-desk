"""The review queue: open cases, show them, and record what a person decides."""

from sqlalchemy import Connection, Engine, text

SYSTEM = "system"

ADD_CASE = text("""
    INSERT INTO cases (type, match_id, ledger_payment_id, bank_line_id)
    VALUES (:type, :match_id, :ledger_payment_id, :bank_line_id)
    RETURNING id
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

ADD_EVENT = text("""
    INSERT INTO case_events (case_id, action, old_status, new_status, actor, note)
    VALUES (:case_id, :action, :old_status, :new_status, :actor, :note)
""")

# The company amount is what was owed, so it is shown when there is one. Several
# bills paid together are added up, but a bill recorded twice is owed only once.
# Money going out is negative. The queue shows and filters its size.
CASE_AMOUNT = """
    CAST(COALESCE(CASE WHEN c.type = 'recorded_twice' THEN max(p.amount_cents)
                  ELSE sum(p.amount_cents) END,
             abs(max(b.amount_cents))) AS BIGINT)
"""

FILTERED_CASES = f"""
    SELECT c.id, c.type, c.status, c.opened_at,
           {CASE_AMOUNT} AS amount_cents,
           COALESCE(min(p.date), min(b.date)) AS date
    FROM cases AS c
    JOIN case_records AS r ON r.case_id = c.id
    LEFT JOIN ledger_payments AS p ON p.id = r.ledger_payment_id
    LEFT JOIN bank_lines AS b ON b.id = r.bank_line_id
    WHERE (CAST(:status AS TEXT) IS NULL OR c.status = :status)
      AND (CAST(:type AS TEXT) IS NULL OR c.type = :type)
    GROUP BY c.id
    HAVING {CASE_AMOUNT} >= :min_amount_cents
       AND (CAST(:before AS DATE) IS NULL
            OR COALESCE(min(p.date), min(b.date)) <= :before)
"""
# With `after`, the list starts right behind that case, even if it is closed.
LIST_CASES = text(f"""
    SELECT * FROM ({FILTERED_CASES}) AS found
    WHERE CAST(:after AS BIGINT) IS NULL
       OR (date, id) > (
           SELECT COALESCE(min(p.date), min(b.date)), CAST(:after AS BIGINT)
           FROM case_records AS r
           LEFT JOIN ledger_payments AS p ON p.id = r.ledger_payment_id
           LEFT JOIN bank_lines AS b ON b.id = r.bank_line_id
           WHERE r.case_id = :after
       )
    ORDER BY date, id
    LIMIT :limit OFFSET :offset
""")
COUNT_CASES = text(f"SELECT count(*) FROM ({FILTERED_CASES}) AS found")

GET_CASE = text("""
    SELECT c.id, c.type, c.status, c.opened_at, c.match_id,
           c.ledger_payment_id, c.bank_line_id,
           m.rule, m.reason, m.status AS match_status
    FROM cases AS c
    LEFT JOIN matches AS m ON m.id = c.match_id
    WHERE c.id = :case_id
""")

GET_PAYMENTS = text("""
    SELECT p.id, p.payment_id, p.reference, p.customer_id, p.amount_cents, p.date
    FROM case_records AS r
    JOIN ledger_payments AS p ON p.id = r.ledger_payment_id
    WHERE r.case_id = :case_id
    ORDER BY p.id
""")

GET_BANK_LINES = text("""
    SELECT b.id, b.bank_id, b.reference, b.amount_cents, b.date, b.description
    FROM case_records AS r
    JOIN bank_lines AS b ON b.id = r.bank_line_id
    WHERE r.case_id = :case_id
    ORDER BY b.date, b.id
""")

GET_EVENTS = text("""
    SELECT action, old_status, new_status, actor, note, created_at
    FROM case_events
    WHERE case_id = :case_id
    ORDER BY id
""")

# Records on the other side that are also waiting without a match. The closest
# amount comes first, then the closest date.
FIND_CANDIDATES = text("""
    SELECT other.id AS case_id,
           COALESCE(p.payment_id, b.bank_id) AS record_id,
           COALESCE(p.reference, b.reference) AS reference,
           COALESCE(p.amount_cents, b.amount_cents) AS amount_cents,
           COALESCE(p.date, b.date) AS date
    FROM cases AS this
    LEFT JOIN ledger_payments AS my_payment ON my_payment.id = this.ledger_payment_id
    LEFT JOIN bank_lines AS my_line ON my_line.id = this.bank_line_id
    JOIN cases AS other
      ON other.status = 'open'
     AND other.match_id IS NULL
     AND other.type <> 'money_returned'
     AND (other.bank_line_id IS NULL) = (this.ledger_payment_id IS NULL)
    LEFT JOIN ledger_payments AS p ON p.id = other.ledger_payment_id
    LEFT JOIN bank_lines AS b ON b.id = other.bank_line_id
    WHERE this.id = :case_id AND this.match_id IS NULL AND this.type <> 'money_returned'
    ORDER BY abs(COALESCE(p.amount_cents, b.amount_cents)
                 - COALESCE(my_payment.amount_cents, my_line.amount_cents)),
             abs(COALESCE(p.date, b.date) - COALESCE(my_payment.date, my_line.date)),
             other.id
    LIMIT 10
""")

# Any number works, as long as every use of the lock has the same one.
QUEUE_LOCK = 20260901


class CaseNotFound(Exception):
    pass


class CaseAlreadyClosed(Exception):
    pass


class DecisionNotAllowed(Exception):
    pass


def lock_queue(connection: Connection) -> None:
    """Let only one run or decision change the queue at a time.

    Anyone else waits here until this transaction ends. Without this, two people
    could decide the same case in the same second.
    """
    connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": QUEUE_LOCK})


def open_case(
    connection: Connection,
    case_type: str,
    note: str,
    *,
    match_id: int | None = None,
    ledger_payment_id: int | None = None,
    bank_line_id: int | None = None,
    actor: str = SYSTEM,
) -> int:
    """Open a case about exactly one thing: a match, a payment or a bank line."""
    case_id = connection.execute(
        ADD_CASE,
        {
            "type": case_type,
            "match_id": match_id,
            "ledger_payment_id": ledger_payment_id,
            "bank_line_id": bank_line_id,
        },
    ).scalar_one()
    _add_event(connection, case_id, "opened", None, "open", actor, note)
    return case_id


def close_case(connection: Connection, case_id: int, action: str, actor: str, note: str) -> None:
    connection.execute(
        text("UPDATE cases SET status = 'closed' WHERE id = :case_id"), {"case_id": case_id}
    )
    _add_event(connection, case_id, action, "open", "closed", actor, note)


def save_match(
    connection: Connection,
    rule: str,
    reason: str,
    status: str,
    payment_ids: list[int],
    line_ids: list[int],
) -> int:
    values = {"rule": rule, "reason": reason, "status": status}
    match_id = connection.execute(ADD_MATCH, values).scalar_one()
    items = [{"ledger_payment_id": i, "bank_line_id": None} for i in payment_ids]
    items += [{"ledger_payment_id": None, "bank_line_id": i} for i in line_ids]
    connection.execute(ADD_MATCH_ITEM, [{"match_id": match_id, **item} for item in items])
    return match_id


def list_cases(
    engine: Engine,
    *,
    status: str | None = "open",
    case_type: str | None = None,
    min_amount_cents: int = 0,
    before=None,
    after: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict:
    """Return one page of the queue, oldest first, and how many cases fit in total."""
    filters = {
        "status": status,
        "type": case_type,
        "min_amount_cents": min_amount_cents,
        "before": before,
        "after": after,
        "limit": limit,
        "offset": offset,
    }
    with engine.connect() as connection:
        rows = [dict(row) for row in connection.execute(LIST_CASES, filters).mappings()]
        total = connection.execute(COUNT_CASES, filters).scalar_one()
    return {"total": total, "cases": rows}


def get_case(engine: Engine, case_id: int) -> dict:
    """Return a case with its records on both sides and its whole history."""
    with engine.connect() as connection:
        case = _find_case(connection, case_id)
        for name, query in (
            ("payments", GET_PAYMENTS),
            ("bank_lines", GET_BANK_LINES),
            ("events", GET_EVENTS),
        ):
            rows = connection.execute(query, {"case_id": case_id}).mappings()
            case[name] = [dict(row) for row in rows]
    return case


def find_candidates(engine: Engine, case_id: int) -> list[dict]:
    """Return waiting records that might belong with this one, most likely first."""
    with engine.connect() as connection:
        _find_case(connection, case_id)
        rows = connection.execute(FIND_CANDIDATES, {"case_id": case_id}).mappings()
        return [dict(row) for row in rows]


def link_cases(
    engine: Engine, case_id: int, other_case_ids: list[int], reviewer: str, note: str
) -> None:
    """Join records that a person found belong together, and close their cases.

    Every record without a match has its own case, so linking records means
    joining cases. There must be at least one record from each side.
    """
    case_ids = sorted({case_id, *other_case_ids})
    with engine.begin() as connection:
        lock_queue(connection)
        cases = [_find_case(connection, i) for i in case_ids]
        for case in cases:
            if case["status"] == "closed":
                raise CaseAlreadyClosed(f"Case {case['id']} is already closed.")
            if case["match_id"] is not None:
                raise DecisionNotAllowed(f"Case {case['id']} already has a suggested match.")
            if case["type"] == "money_returned":
                raise DecisionNotAllowed(f"Case {case['id']} is about money going out.")

        payment_ids = [c["ledger_payment_id"] for c in cases if c["ledger_payment_id"]]
        line_ids = [c["bank_line_id"] for c in cases if c["bank_line_id"]]
        if not payment_ids or not line_ids:
            raise DecisionNotAllowed("Link at least one company record and one bank line.")

        save_match(connection, "linked_by_person", note, "approved", payment_ids, line_ids)
        together = ", ".join(str(i) for i in case_ids)
        for i in case_ids:
            close_case(connection, i, "link", reviewer, f"{note} (Linked cases: {together})")


def decide_case(engine: Engine, case_id: int, decision: str, reviewer: str, note: str) -> None:
    """Record a person's decision and close the case.

    approve: these records do belong together
    reject:  they don't, so each record goes back in the queue on its own
    resolve: for a record without a match; the note says what was found out
    """
    with engine.begin() as connection:
        lock_queue(connection)
        case = _find_case(connection, case_id)
        if case["status"] == "closed":
            raise CaseAlreadyClosed(f"Case {case_id} is already closed.")
        allowed = ["resolve"] if case["match_id"] is None else ["approve", "reject"]
        if decision not in allowed:
            raise DecisionNotAllowed(f"This case can only take: {', '.join(allowed)}.")

        close_case(connection, case_id, decision, reviewer, note)
        if decision == "resolve":
            return

        if decision == "approve" and case["rule"] == "recorded_twice":
            _keep_waiting_for_money(connection, case_id, reviewer)

        new_status = "approved" if decision == "approve" else "rejected"
        connection.execute(
            text("UPDATE matches SET status = :status WHERE id = :match_id"),
            {"status": new_status, "match_id": case["match_id"]},
        )
        if decision == "reject":
            _return_records(connection, case_id, reviewer)


def _keep_waiting_for_money(connection: Connection, case_id: int, reviewer: str) -> None:
    """After a confirmed repeat, one payment is still owed if none has arrived."""
    if connection.execute(GET_BANK_LINES, {"case_id": case_id}).first() is not None:
        return
    kept, *repeats = connection.execute(GET_PAYMENTS, {"case_id": case_id}).all()
    note = (
        f"Case {case_id} confirmed that {', '.join(r.payment_id for r in repeats)} repeats "
        "this payment. No bank line has been found for it yet."
    )
    open_case(connection, "unmatched_payment", note, ledger_payment_id=kept.id, actor=reviewer)


def _return_records(connection: Connection, case_id: int, reviewer: str) -> None:
    """Open a separate case for each record of a rejected match."""
    note = f"The match in case {case_id} was rejected."
    for row in connection.execute(GET_PAYMENTS, {"case_id": case_id}).all():
        open_case(connection, "unmatched_payment", note, ledger_payment_id=row.id, actor=reviewer)
    for row in connection.execute(GET_BANK_LINES, {"case_id": case_id}).all():
        open_case(connection, "unmatched_bank_line", note, bank_line_id=row.id, actor=reviewer)


def _find_case(connection: Connection, case_id: int) -> dict:
    row = connection.execute(GET_CASE, {"case_id": case_id}).mappings().one_or_none()
    if row is None:
        raise CaseNotFound(f"There is no case {case_id}.")
    return dict(row)


def _add_event(connection, case_id, action, old_status, new_status, actor, note) -> None:
    connection.execute(
        ADD_EVENT,
        {
            "case_id": case_id,
            "action": action,
            "old_status": old_status,
            "new_status": new_status,
            "actor": actor,
            "note": note,
        },
    )
