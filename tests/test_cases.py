"""Checks on running the rules, opening cases and deciding them."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.cases import (
    CaseAlreadyClosed,
    CaseNotFound,
    DecisionNotAllowed,
    decide_case,
    find_candidates,
    get_case,
    link_cases,
    list_cases,
)
from app.importer import import_file
from app.runs import NothingToMatch, run_matching
from generate_data import write_files


def load(engine, payments=(), bank_lines=()):
    """Import short rows such as ("P1", "INV-1", "10.00", "2026-09-01")."""
    if payments:
        rows = [f"{i},{ref},C1,{amount},{day}" for i, ref, amount, day in payments]
        text_ = "\n".join(["payment_id,reference,customer_id,amount,date", *rows])
        assert import_file(engine, "c.csv", text_.encode(), "company").status == "loaded"
    if bank_lines:
        rows = [f"{i},{ref},{amount},{day},WIRE" for i, ref, amount, day in bank_lines]
        text_ = "\n".join(["bank_id,reference,amount,date,description", *rows])
        assert import_file(engine, "b.csv", text_.encode(), "bank").status == "loaded"


def query(engine, statement):
    with engine.connect() as connection:
        return [tuple(row) for row in connection.execute(text(statement))]


def queue(engine):
    return [(c["id"], c["type"]) for c in list_cases(engine)["cases"]]


@pytest.fixture
def fee_case(engine):
    """A database with one open case: a payment that arrived $2.50 short."""
    load(
        engine,
        [("P1", "INV-1", "100.00", "2026-09-01")],
        [("B1", "INV-1", "97.50", "2026-09-01")],
    )
    run_matching(engine)
    [(case_id, case_type)] = queue(engine)
    assert case_type == "bank_fee"
    return case_id


# --- Running the rules ---


def test_whole_month(engine, tmp_path):
    write_files(1, tmp_path)
    for name, kind in (("company_records.csv", "company"), ("bank_statement.csv", "bank")):
        import_file(engine, name, (tmp_path / "sample_data" / name).read_bytes(), kind)

    assert run_matching(engine, spot_check_share=0) == {
        "automatic": 430,
        "spot_checks": 0,
        "suggested": 64,
        "unmatched_payments": 30,  # 10 truly missing and 20 in hard cases
        "unmatched_bank_lines": 25,  # 8 unknown and 17 in the same hard cases
        "returned_payments": 2,
    }
    # Every record is accounted for exactly once: in a match or in its own case.
    # Four lines are ordinary money going out, which needs neither.
    for table, column, neither in (
        ("ledger_payments", "ledger_payment_id", 0),
        ("bank_lines", "bank_line_id", 4),
    ):
        assert query(
            engine,
            f"""
            SELECT count(*) FROM {table} AS t WHERE 1 <>
                (SELECT count(*) FROM match_items WHERE {column} = t.id)
              + (SELECT count(*) FROM cases WHERE {column} = t.id)
            """,
        ) == [(neither,)]


def test_bills_paid_together_are_one_case_with_the_total(engine):
    load(
        engine,
        [("P1", "INV-1", "100.00", "2026-09-01"), ("P2", "INV-2", "200.00", "2026-09-02")],
        [("B1", "INV-2", "300.00", "2026-09-03")],
    )
    run_matching(engine)
    [case] = list_cases(engine)["cases"]
    assert (case["type"], case["amount_cents"]) == ("combined_payment", 30000)

    decide_case(engine, case["id"], "approve", "Amy", "The customer sent a list of bills.")
    assert query(engine, "SELECT DISTINCT result FROM record_results") == [("reviewed",)]
    assert queue(engine) == []


def test_a_payment_recorded_twice_counts_its_amount_once(engine):
    load(
        engine,
        [("P1", "INV-1", "100.00", "2026-09-01"), ("P2", "INV-1", "100.00", "2026-09-01")],
        [("B1", "INV-1", "100.00", "2026-09-01")],
    )
    run_matching(engine)
    [case] = list_cases(engine)["cases"]
    assert (case["type"], case["amount_cents"]) == ("recorded_twice", 10000)


def test_running_twice_adds_nothing(engine, fee_case):
    before = query(engine, "SELECT count(*) FROM case_events")
    assert sum(run_matching(engine).values()) == 0
    assert query(engine, "SELECT count(*) FROM case_events") == before


def test_run_needs_both_files(engine):
    load(engine, [("P1", "INV-1", "100.00", "2026-09-01")])
    with pytest.raises(NothingToMatch):
        run_matching(engine)
    assert queue(engine) == []


def test_later_import_answers_a_waiting_case(engine):
    """The bank line for P1 arrives in the next file."""
    load(
        engine,
        [("P1", "INV-1", "100.00", "2026-09-30")],
        [("B1", "INV-9", "55.00", "2026-09-30")],
    )
    run_matching(engine)
    waiting = dict((case_type, i) for i, case_type in queue(engine))
    load(engine, bank_lines=[("B2", "INV-1", "100.00", "2026-10-01")])

    assert run_matching(engine, spot_check_share=0)["automatic"] == 1
    case = get_case(engine, waiting["unmatched_payment"])
    assert case["status"] == "closed"
    assert [(e["action"], e["actor"]) for e in case["events"]] == [
        ("opened", "system"),
        ("matched", "system"),
    ]
    assert queue(engine) == [(waiting["unmatched_bank_line"], "unmatched_bank_line")]


def test_a_reference_used_in_an_earlier_import_goes_to_a_person(engine):
    """The same bill is recorded and paid again in the next month's files."""
    load(
        engine, [("P1", "INV-1", "100.00", "2026-09-01")], [("B1", "INV-1", "100.00", "2026-09-01")]
    )
    assert run_matching(engine, spot_check_share=0)["automatic"] == 1
    load(
        engine, [("P2", "INV-1", "100.00", "2026-10-01")], [("B2", "INV-1", "100.00", "2026-10-01")]
    )

    counts = run_matching(engine, spot_check_share=0)
    assert (counts["automatic"], counts["suggested"]) == (0, 1)
    [(case_id, case_type)] = queue(engine)
    assert case_type == "used_before"
    reason = get_case(engine, case_id)["reason"]
    assert "P1" in reason and "B1" in reason


def test_an_unmatched_record_also_warns_about_an_earlier_reference(engine):
    load(
        engine, [("P1", "INV-1", "100.00", "2026-09-01")], [("B1", "INV-1", "100.00", "2026-09-01")]
    )
    run_matching(engine, spot_check_share=0)
    load(engine, [("P2", "INV-1", "100.00", "2026-10-01")])
    run_matching(engine, spot_check_share=0)
    [(case_id, case_type)] = queue(engine)
    assert case_type == "unmatched_payment"
    assert "P1" in get_case(engine, case_id)["events"][0]["note"]


def test_a_reference_written_differently_is_still_noticed_as_a_repeat(engine):
    load(engine, [("P1", "INV-1", "10.00", "2026-09-01")], [("B1", "INV-1", "10.00", "2026-09-01")])
    run_matching(engine, spot_check_share=0)
    load(engine, bank_lines=[("B2", "inv 1", "10.00", "2026-10-01")])
    run_matching(engine)
    [(case_id, _)] = queue(engine)
    assert "P1, B1" in get_case(engine, case_id)["events"][0]["note"]


def test_money_going_out_needs_nobody(engine):
    load(engine, [("P1", "INV-1", "20.00", "2026-09-01")], [("B1", "", "-20.00", "2026-09-01")])
    counts = run_matching(engine)
    assert (counts["unmatched_bank_lines"], counts["returned_payments"]) == (0, 0)
    assert [case_type for _, case_type in queue(engine)] == ["unmatched_payment"]


@pytest.mark.parametrize("same_file", [True, False])
def test_a_returned_payment_goes_to_a_person(engine, same_file):
    """The money may leave again in the same file or a month later."""
    paid, returned = ("B1", "INV-1", "20.00", "2026-09-01"), ("B2", "inv1", "-20.00", "2026-09-05")
    payment = [("P1", "INV-1", "20.00", "2026-09-01")]
    if same_file:
        load(engine, payment, [paid, returned])
    else:
        load(engine, payment, [paid])
        run_matching(engine, spot_check_share=0)
        load(engine, bank_lines=[returned])
    assert run_matching(engine, spot_check_share=0)["returned_payments"] == 1
    assert run_matching(engine, spot_check_share=0)["returned_payments"] == 0  # only one case

    [case] = list_cases(engine)["cases"]
    assert (case["type"], case["amount_cents"]) == ("money_returned", 2000)
    assert "P1" in get_case(engine, case["id"])["events"][0]["note"]
    decide_case(engine, case["id"], "resolve", "Amy", "The cheque bounced. Billed again.")
    assert run_matching(engine)["returned_payments"] == 0


def test_a_returned_payment_cannot_be_linked(engine):
    load(
        engine,
        [("P1", "INV-1", "20.00", "2026-09-01"), ("P2", "INV-2", "20.00", "2026-09-01")],
        [("B1", "INV-1", "-20.00", "2026-09-01")],
    )
    run_matching(engine)
    types = {case_type: case_id for case_id, case_type in queue(engine)}
    returned, waiting = types["money_returned"], types["unmatched_payment"]
    assert find_candidates(engine, returned) == find_candidates(engine, waiting) == []
    with pytest.raises(DecisionNotAllowed):
        link_cases(engine, waiting, [returned], "Amy", "Same amount.")


def test_blank_references_are_not_repeats(engine):
    load(engine, [("P1", "INV-1", "10.00", "2026-09-01")], [("B1", "", "55.00", "2026-09-01")])
    run_matching(engine)
    [line_case] = [i for i, case_type in queue(engine) if case_type == "unmatched_bank_line"]
    decide_case(engine, line_case, "resolve", "Amy", "Interest.")
    load(engine, bank_lines=[("B2", "", "66.00", "2026-10-01")])
    run_matching(engine)
    [new] = [i for i, case_type in queue(engine) if case_type == "unmatched_bank_line"]
    assert "used before" not in get_case(engine, new)["events"][0]["note"]


def test_the_next_case_can_be_found_anywhere_in_a_long_queue(engine):
    days = [f"2026-09-{day:02d}" for day in range(1, 29)] * 10
    load(
        engine,
        [(f"P{i}", f"INV-{i}", "10.00", day) for i, day in enumerate(days)],
        [("B1", "INV-X", "99.00", "2026-09-30")],
    )
    run_matching(engine)
    cases = list_cases(engine, limit=300)["cases"]
    assert len(cases) == 281
    this, following = cases[250], cases[251]
    decide_case(engine, this["id"], "resolve", "Amy", "Checked.")
    assert list_cases(engine, after=this["id"], limit=1)["cases"][0]["id"] == following["id"]
    assert list_cases(engine, after=cases[-1]["id"])["cases"] == []


def test_spot_checks_show_automatic_matches_to_a_person(engine):
    load(
        engine,
        [("P1", "INV-1", "100.00", "2026-09-01")],
        [("B1", "INV-1", "100.00", "2026-09-01")],
    )
    counts = run_matching(engine, spot_check_share=1)
    assert (counts["automatic"], counts["spot_checks"]) == (1, 1)
    [(_, case_type)] = queue(engine)
    assert case_type == "spot_check"


# --- Deciding a case ---


def test_approve(engine, fee_case):
    decide_case(engine, fee_case, "approve", "Amy", "The bank confirmed the fee.")
    case = get_case(engine, fee_case)
    assert (case["status"], case["match_status"]) == ("closed", "approved")
    last = case["events"][-1]
    assert (last["action"], last["old_status"], last["new_status"], last["actor"]) == (
        "approve",
        "open",
        "closed",
        "Amy",
    )
    assert last["note"] == "The bank confirmed the fee."
    assert queue(engine) == []


def test_reject_returns_each_record_and_is_never_suggested_again(engine, fee_case):
    decide_case(engine, fee_case, "reject", "Amy", "Different customers.")
    assert get_case(engine, fee_case)["match_status"] == "rejected"
    assert [t for _, t in queue(engine)] == ["unmatched_payment", "unmatched_bank_line"]
    assert sum(run_matching(engine).values()) == 0
    assert len(queue(engine)) == 2


def test_resolve_a_record_without_a_match(engine, fee_case):
    decide_case(engine, fee_case, "reject", "Amy", "Different customers.")
    for case_id, _ in queue(engine):
        decide_case(engine, case_id, "resolve", "Amy", "Called the customer.")
    assert queue(engine) == []
    assert sum(run_matching(engine).values()) == 0


def test_wrong_kind_of_decision_changes_nothing(engine, fee_case):
    with pytest.raises(DecisionNotAllowed):
        decide_case(engine, fee_case, "resolve", "Amy", "Note.")
    case = get_case(engine, fee_case)
    assert case["status"] == "open" and len(case["events"]) == 1


def test_closed_case_cannot_be_decided_again(engine, fee_case):
    decide_case(engine, fee_case, "approve", "Amy", "Yes.")
    with pytest.raises(CaseAlreadyClosed):
        decide_case(engine, fee_case, "reject", "Ben", "No.")
    assert get_case(engine, fee_case)["match_status"] == "approved"


def test_two_people_deciding_at_once(engine, fee_case):
    def decide(name):
        try:
            decide_case(engine, fee_case, "reject", name, "Note.")
            return "done"
        except CaseAlreadyClosed:
            return "too late"

    with ThreadPoolExecutor(5) as pool:
        results = list(pool.map(decide, ["Amy", "Ben", "Cam", "Dee", "Eli"]))
    assert sorted(results) == ["done"] + ["too late"] * 4
    assert len(queue(engine)) == 2


def test_unknown_case(engine):
    with pytest.raises(CaseNotFound):
        get_case(engine, 999)


@pytest.mark.parametrize(
    "statement", ["UPDATE case_events SET note = 'changed'", "DELETE FROM case_events"]
)
def test_database_refuses_to_change_history(engine, fee_case, statement):
    with pytest.raises(DBAPIError, match="only be added to"), engine.begin() as connection:
        connection.execute(text(statement))


# --- Linking records by hand ---


@pytest.fixture
def blank_reference(engine):
    """P1 and B1 belong together, but the bank gave no reference."""
    load(
        engine,
        [("P1", "INV-1", "100.00", "2026-09-01"), ("P2", "INV-2", "70.00", "2026-09-01")],
        [("B1", "", "100.00", "2026-09-02"), ("B2", "", "55.00", "2026-09-02")],
    )
    run_matching(engine)
    cases = [get_case(engine, i) for i, _ in queue(engine)]
    return {
        (c["payments"] or c["bank_lines"])[0]["payment_id" if c["payments"] else "bank_id"]: c["id"]
        for c in cases
    }


def test_candidates_come_from_the_other_side_closest_first(engine, blank_reference):
    ids = blank_reference
    for start, expected in (("P1", ["B1", "B2"]), ("B2", ["P2", "P1"])):
        found = find_candidates(engine, ids[start])
        assert [c["record_id"] for c in found] == expected
        assert [c["case_id"] for c in found] == [ids[i] for i in expected]


def test_link_closes_every_case_and_saves_one_match(engine, blank_reference):
    ids = blank_reference
    link_cases(engine, ids["P1"], [ids["B1"]], "Amy", "Same amount, one day apart.")
    for name in ("P1", "B1"):
        case = get_case(engine, ids[name])
        assert case["status"] == "closed"
        assert case["events"][-1]["action"] == "link"
    assert query(engine, "SELECT rule, status, reason FROM matches") == [
        ("linked_by_person", "approved", "Same amount, one day apart.")
    ]
    assert query(engine, "SELECT count(*) FROM match_items") == [(2,)]
    assert len(queue(engine)) == 2
    assert sum(run_matching(engine).values()) == 0


def test_link_needs_both_sides(engine, blank_reference):
    ids = blank_reference
    for others in ([ids["P1"]], [ids["P2"]]):
        with pytest.raises(DecisionNotAllowed):
            link_cases(engine, ids["P1"], others, "Amy", "Note.")
    assert len(queue(engine)) == 4


def test_link_refuses_a_closed_case(engine, blank_reference):
    ids = blank_reference
    decide_case(engine, ids["B1"], "resolve", "Ben", "Refunded.")
    with pytest.raises(CaseAlreadyClosed):
        link_cases(engine, ids["P1"], [ids["B1"]], "Amy", "Note.")
    assert get_case(engine, ids["P1"])["status"] == "open"


def test_link_refuses_a_case_with_a_match(engine, fee_case):
    assert find_candidates(engine, fee_case) == []
    with pytest.raises(DecisionNotAllowed):
        link_cases(engine, fee_case, [fee_case], "Amy", "Note.")
