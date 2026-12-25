"""Checks on the matching rules. No database needed."""

from datetime import date, timedelta

import pytest

from app.matching import (
    BankLine,
    Match,
    Payment,
    bank_fee,
    clean_reference,
    combined_payment,
    exact_match,
    late_arrival,
    one_typo_apart,
    recorded_twice,
    reference_typo,
    run_rules,
    split_payment,
)
from generate_data import generate


def payment(payment_id, reference="INV-1", cents=10000, day=1):
    return Payment(payment_id, reference, cents, date(2026, 9, day))


def line(bank_id, reference="INV-1", cents=10000, day=1):
    return BankLine(bank_id, reference, cents, date(2026, 9, day))


# --- Running the rules in order ---


def test_a_used_record_is_not_offered_to_the_next_rule():
    offered = []

    def take_first(payments, bank_lines):
        offered.append((len(payments), len(bank_lines)))
        return [Match("test", False, payments[:1], bank_lines[:1], "Test.")]

    matches, payments_left, lines_left = run_rules(
        [payment("P1"), payment("P2"), payment("P3")],
        [line("B1"), line("B2")],
        rules=[take_first, take_first],
    )
    assert offered == [(3, 2), (2, 1)]
    assert len(matches) == 2
    assert payments_left == [payment("P3")]
    assert lines_left == []


# --- References written in different ways ---


@pytest.mark.parametrize(
    "written, clean",
    [
        ("INV-123456", "INV-123456"),
        ("inv-123456", "INV-123456"),
        ("INV123456", "INV-123456"),
        ("INV 123456", "INV-123456"),
        ("Payment INV-123456", "INV-123456"),
        ("Invoice #123456 thanks", "INV-123456"),
        # Not certain, so nothing is changed.
        ("", ""),
        ("123456", "123456"),
        ("PO-77", "PO-77"),
        ("INV-1 and INV-2", "INV-1 and INV-2"),
        ("INV-123 456", "INV-123 456"),
        ("INV-123456A", "INV-123456A"),
    ],
)
def test_clean_reference(written, clean):
    assert clean_reference(written) == clean


def test_a_reference_in_another_style_is_suggested_not_closed():
    paid, bank = payment("P1", "INV-1"), line("B1", "Payment inv 1")
    [match], _, _ = run_rules([paid], [bank])
    assert (match.rule, match.automatic) == ("reference_style", False)
    assert match.bank_lines == [bank]  # shown as the bank wrote it
    assert '"Payment inv 1"' in match.reason


def test_other_rules_also_understand_another_style():
    paid, bank = payment("P1", "INV-1", cents=10000), line("B1", "inv1", cents=9750)
    [match], _, _ = run_rules([paid], [bank])
    assert match.rule == "bank_fee" and '"inv1"' in match.reason
    [match], _, _ = run_rules([payment("P1", "INV-1"), payment("P2", "inv 1")], [])
    assert match.rule == "recorded_twice"


def test_records_left_over_keep_their_own_reference():
    _, payments_left, lines_left = run_rules([payment("P1", "inv 1")], [line("B1", "inv 345")])
    assert payments_left == [payment("P1", "inv 1")]
    assert lines_left == [line("B1", "inv 345")]


def test_money_going_out_is_never_matched():
    out = line("B1", "INV-1", cents=-10000)
    matches, _, lines_left = run_rules([payment("P1", "INV-1")], [out, line("B2", "INV-1")])
    assert [m.bank_lines[0].bank_id for m in matches if m.automatic] == ["B2"]
    assert lines_left == []


# --- Rule 1: recorded twice ---


def test_rule_1_finds_a_payment_recorded_twice():
    first, second, bank = payment("P1"), payment("P2"), line("B1")
    [match] = recorded_twice([first, second], [bank])
    assert match.rule == "recorded_twice"
    assert match.automatic is False
    assert match.payments == [first, second]
    assert match.bank_lines == [bank]
    assert "INV-1" in match.reason


def test_rule_1_ignores_different_references():
    """Same amount and same day, but two real payments."""
    payments = [payment("P1", "INV-1"), payment("P2", "INV-2")]
    assert recorded_twice(payments, [line("B1", "INV-1"), line("B2", "INV-2")]) == []


def test_rule_1_leaves_out_other_bank_lines():
    payments = [payment("P1"), payment("P2")]
    [match] = recorded_twice(payments, [line("B1", "INV-9"), line("B2", "INV-1")])
    assert match.bank_lines == [line("B2", "INV-1")]


def test_rule_1_works_when_the_bank_has_nothing():
    [match] = recorded_twice([payment("P1"), payment("P2")], [])
    assert match.bank_lines == []


def test_rule_1_gives_one_match_for_three_copies():
    payments = [payment("P1"), payment("P2"), payment("P3")]
    [match] = recorded_twice(payments, [])
    assert match.payments == payments


def test_rule_1_gives_one_match_for_each_repeated_reference():
    payments = [
        payment("P1", "INV-1"),
        payment("P2", "INV-2"),
        payment("P3", "INV-1"),
        payment("P4", "INV-2"),
    ]
    matches = recorded_twice(payments, [])
    assert {m.payments[0].reference for m in matches} == {"INV-1", "INV-2"}
    assert len(matches) == 2


def test_rule_1_finds_all_five_in_the_made_up_month():
    payments, bank_lines, groups = generate(1)
    matches = recorded_twice(payments, bank_lines)
    found = {frozenset(p.payment_id for p in m.payments) for m in matches}
    expected = {
        frozenset(p.payment_id for p in g.payments)
        for g in groups
        if g.situation == "recorded_twice"
    }
    assert found == expected and len(matches) == 5


# --- Rule 2: exact match ---


def test_rule_2_matches_when_everything_agrees():
    paid, bank = payment("P1"), line("B1")
    [match] = exact_match([paid], [bank])
    assert match.rule == "exact_match"
    assert match.automatic is True
    assert match.payments == [paid]
    assert match.bank_lines == [bank]
    assert "INV-1" in match.reason


@pytest.mark.parametrize(
    "bank_day, matched",
    [
        (9, False),  # the bank can't receive money before it was sent
        (10, True),
        (13, True),  # 3 days late: the limit
        (14, False),
    ],
)
def test_rule_2_allows_0_to_3_days(bank_day, matched):
    found = exact_match([payment("P1", day=10)], [line("B1", day=bank_day)])
    assert len(found) == matched


@pytest.mark.parametrize("bank_cents", [9999, 10001])
def test_rule_2_refuses_a_difference_of_one_cent(bank_cents):
    assert exact_match([payment("P1")], [line("B1", cents=bank_cents)]) == []


def test_rule_2_refuses_a_different_reference():
    assert exact_match([payment("P1", "INV-1")], [line("B1", "INV-2")]) == []


def test_rule_2_leaves_out_a_payment_the_bank_never_received():
    assert exact_match([payment("P1")], []) == []


@pytest.mark.parametrize("second_cents", [10000, 3000])
def test_rule_2_never_chooses_between_two_bank_lines(second_cents):
    """Even if one of them fits perfectly, a person should see both."""
    lines = [line("B1"), line("B2", cents=second_cents)]
    assert exact_match([payment("P1")], lines) == []


def test_rule_2_uses_the_reference_when_amount_and_day_are_the_same():
    payments = [payment("P1", "INV-1"), payment("P2", "INV-2")]
    lines = [line("B2", "INV-2"), line("B1", "INV-1")]
    pairs = {
        (m.payments[0].payment_id, m.bank_lines[0].bank_id) for m in exact_match(payments, lines)
    }
    assert pairs == {("P1", "B1"), ("P2", "B2")}


def test_rule_2_reason_never_names_another_bank_line():
    """A reason that points to the wrong record is worse than no reason."""
    payments = [payment("P1", "INV-1"), payment("P2", "INV-2")]
    lines = [line("B1", "INV-1"), line("B2", "INV-2")]
    first, second = exact_match(payments, lines)
    assert "B2" not in first.reason
    assert "B1" not in second.reason


def test_a_payment_recorded_twice_is_never_closed_automatically():
    """Rule 1 must take these records before rule 2 can see them."""
    matches, _, _ = run_rules(
        [payment("P1"), payment("P2")],
        [line("B1")],
        rules=[recorded_twice, exact_match],
    )
    assert [m.rule for m in matches] == ["recorded_twice"]


@pytest.mark.parametrize("seed", range(1, 6))
def test_rule_2_closes_every_automatic_case_and_nothing_else(seed):
    payments, bank_lines, groups = generate(seed)
    matches, _, _ = run_rules(payments, bank_lines, rules=[recorded_twice, exact_match])
    found = {(m.payments[0].payment_id, m.bank_lines[0].bank_id) for m in matches if m.automatic}
    expected = {
        (g.payments[0].payment_id, g.bank_lines[0].bank_id)
        for g in groups
        if g.expected == "automatic"
    }
    assert found == expected and len(found) == 430


# --- Rule 3: split payment ---


def test_rule_3_finds_a_payment_in_two_parts():
    paid = payment("P1", cents=10000)
    parts = [line("B1", cents=6000), line("B2", cents=4000, day=3)]
    [match] = split_payment([paid], parts)
    assert match.rule == "split_payment"
    assert match.automatic is False
    assert match.payments == [paid]
    assert match.bank_lines == parts
    for expected in ("INV-1", "B1", "B2"):  # the reviewer sees every part
        assert expected in match.reason


def test_rule_3_finds_a_payment_in_three_parts():
    parts = [line("B1", cents=5000), line("B2", cents=3000), line("B3", cents=2000)]
    [match] = split_payment([payment("P1", cents=10000)], parts)
    assert match.bank_lines == parts


@pytest.mark.parametrize("last_part", [3999, 4001])
def test_rule_3_refuses_a_total_that_is_one_cent_off(last_part):
    parts = [line("B1", cents=6000), line("B2", cents=last_part)]
    assert split_payment([payment("P1", cents=10000)], parts) == []


def test_rule_3_ignores_a_single_bank_line():
    """One line for the full amount is not a split payment."""
    assert split_payment([payment("P1")], [line("B1")]) == []


def test_rule_3_ignores_a_payment_the_bank_never_received():
    assert split_payment([payment("P1")], []) == []


def test_rule_3_only_adds_lines_with_the_same_reference():
    lines = [line("B1", "INV-1", cents=6000), line("B2", "INV-2", cents=4000)]
    assert split_payment([payment("P1", "INV-1", cents=10000)], lines) == []


@pytest.mark.parametrize("seed", range(1, 6))
def test_rule_3_finds_all_ten_in_the_made_up_month(seed):
    payments, bank_lines, groups = generate(seed)
    matches, _, _ = run_rules(
        payments, bank_lines, rules=[recorded_twice, exact_match, split_payment]
    )
    found = {
        (m.payments[0].payment_id, frozenset(b.bank_id for b in m.bank_lines))
        for m in matches
        if m.rule == "split_payment"
    }
    expected = {
        (g.payments[0].payment_id, frozenset(b.bank_id for b in g.bank_lines))
        for g in groups
        if g.situation == "split_payment"
    }
    assert found == expected and len(found) == 10


# --- Rule 4: bank fee ---


def test_rule_4_finds_a_fee():
    paid, bank = payment("P1", cents=10000), line("B1", cents=9750)
    [match] = bank_fee([paid], [bank])
    assert match.rule == "bank_fee"
    assert match.automatic is False
    assert match.payments == [paid]
    assert match.bank_lines == [bank]
    for expected in ("INV-1", "B1", "$2.50"):
        assert expected in match.reason


@pytest.mark.parametrize(
    "missing_cents, matched",
    [
        (-1, False),  # the bank received more, so this is not a fee
        (0, False),  # nothing is missing
        (1, True),
        (500, True),  # $5.00: the limit
        (501, False),  # $5.01
    ],
)
def test_rule_4_allows_1_cent_to_5_dollars(missing_cents, matched):
    bank = line("B1", cents=10000 - missing_cents)
    assert len(bank_fee([payment("P1", cents=10000)], [bank])) == matched


def test_rule_4_refuses_a_different_reference():
    paid, bank = payment("P1", "INV-1"), line("B1", "INV-2", cents=9750)
    assert bank_fee([paid], [bank]) == []


def test_rule_4_ignores_a_payment_the_bank_never_received():
    assert bank_fee([payment("P1")], []) == []


def test_rule_4_never_chooses_between_two_bank_lines():
    lines = [line("B1", cents=9750), line("B2", cents=9850)]
    assert bank_fee([payment("P1", cents=10000)], lines) == []


def test_rule_4_reason_never_names_another_bank_line():
    payments = [payment("P1", "INV-1"), payment("P2", "INV-2")]
    lines = [line("B1", "INV-1", cents=9750), line("B2", "INV-2", cents=9850)]
    first, second = bank_fee(payments, lines)
    assert "B2" not in first.reason
    assert "B1" not in second.reason


@pytest.mark.parametrize("seed", range(1, 6))
def test_rule_4_finds_all_ten_in_the_made_up_month(seed):
    payments, bank_lines, groups = generate(seed)
    matches, _, _ = run_rules(
        payments,
        bank_lines,
        rules=[recorded_twice, exact_match, split_payment, bank_fee],
    )
    found = {
        (m.payments[0].payment_id, m.bank_lines[0].bank_id) for m in matches if m.rule == "bank_fee"
    }
    expected = {
        (g.payments[0].payment_id, g.bank_lines[0].bank_id)
        for g in groups
        if g.situation == "bank_fee"
    }
    assert found == expected and len(found) == 10


# --- Rule 5: late arrival ---


def test_rule_5_finds_a_late_payment():
    paid, bank = payment("P1", day=1), line("B1", day=8)
    [match] = late_arrival([paid], [bank])
    assert match.rule == "late_arrival"
    assert match.automatic is False
    assert match.payments == [paid]
    assert match.bank_lines == [bank]
    for expected in ("INV-1", "B1", "7 days"):
        assert expected in match.reason


@pytest.mark.parametrize(
    "days_late, matched",
    [
        (-1, False),
        (3, False),  # rule 2 closes this one
        (4, True),
        (30, True),  # the limit
        (31, False),
    ],
)
def test_rule_5_allows_4_to_30_days(days_late, matched):
    paid = payment("P1", day=2)
    bank = BankLine("B1", "INV-1", 10000, paid.date + timedelta(days=days_late))
    assert len(late_arrival([paid], [bank])) == matched


def test_rule_5_refuses_a_different_amount_or_reference():
    paid = payment("P1", "INV-1", cents=10000, day=1)
    assert late_arrival([paid], [line("B1", "INV-1", cents=9999, day=8)]) == []
    assert late_arrival([paid], [line("B1", "INV-2", cents=10000, day=8)]) == []


def test_rule_5_never_chooses_between_two_bank_lines():
    lines = [line("B1", day=8), line("B2", day=9)]
    assert late_arrival([payment("P1", day=1)], lines) == []


def test_exact_reference_wins_over_a_typo():
    """B1 is 1 typo from P2, but it has exactly the reference of P1."""
    payments = [payment("P1", "INV-123456", day=1), payment("P2", "INV-123465", day=8)]
    matches, _, _ = run_rules(payments, [line("B1", "INV-123456", day=8)])
    [match] = matches
    assert match.rule == "late_arrival"
    assert match.payments[0].payment_id == "P1"


@pytest.mark.parametrize("seed", range(1, 6))
def test_rule_5_finds_all_six_in_the_made_up_month(seed):
    payments, bank_lines, groups = generate(seed)
    matches, _, _ = run_rules(payments, bank_lines)
    found = {
        (m.payments[0].payment_id, m.bank_lines[0].bank_id)
        for m in matches
        if m.rule == "late_arrival"
    }
    expected = {
        (g.payments[0].payment_id, g.bank_lines[0].bank_id)
        for g in groups
        if g.situation == "very_late"
    }
    assert found == expected and len(found) == 6


# --- Rule 6: several bills paid together ---


def bill(payment_id, reference, cents, day=1, customer_id="C1"):
    return Payment(payment_id, reference, cents, date(2026, 9, day), customer_id)


def test_rule_6_finds_bills_paid_with_one_transfer():
    first, second = bill("P1", "INV-1", 10000), bill("P2", "INV-2", 20000, day=4)
    unrelated = bill("P3", "INV-3", 555)
    bank = line("B1", "INV-2", 30000, day=5)
    [match] = combined_payment([first, second, unrelated], [bank])
    assert match.rule == "combined_payment"
    assert match.automatic is False
    assert match.payments == [second, first]  # the bill named by the bank comes first
    assert match.bank_lines == [bank]
    assert all(word in match.reason for word in ("B1", "INV-2", "P1", "P2", "C1"))


def test_rule_6_takes_up_to_four_bills():
    bills = [bill(f"P{i}", f"INV-{i}", 10**i) for i in range(1, 6)]
    assert combined_payment(bills, [line("B1", "INV-1", 11110)])[0].payments == bills[:4]
    assert combined_payment(bills, [line("B1", "INV-1", 111110)]) == []


@pytest.mark.parametrize(
    "second, bank",
    [
        (bill("P2", "INV-2", 20000), line("B1", "INV-1", 29999)),  # one cent short
        (bill("P2", "INV-2", 20000, customer_id="C2"), line("B1", "INV-1", 30000)),
        (bill("P2", "INV-2", 20000), line("B1", "", 30000)),  # nothing names a bill
        (bill("P2", "INV-2", 20000), line("B1", "INV-9", 30000)),
        (bill("P2", "INV-2", 20000, day=3), line("B1", "INV-1", 30000, day=2)),  # too early
    ],
)
def test_rule_6_leaves_out_anything_that_does_not_fit(second, bank):
    assert combined_payment([bill("P1", "INV-1", 10000), second], [bank]) == []


@pytest.mark.parametrize("days, found", [(30, 1), (31, 0)])
def test_rule_6_date_limit(days, found):
    bills = [bill("P1", "INV-1", 10000), bill("P2", "INV-2", 20000)]
    bank = BankLine("B1", "INV-1", 30000, date(2026, 9, 1) + timedelta(days=days))
    assert len(combined_payment(bills, [bank])) == found


def test_rule_6_needs_a_known_customer():
    bills = [bill("P1", "INV-1", 10000, customer_id=""), bill("P2", "INV-2", 20000, customer_id="")]
    assert combined_payment(bills, [line("B1", "INV-1", 30000)]) == []


def test_rule_6_never_guesses_between_two_sets_of_bills():
    bills = [bill("P1", "INV-1", 10000), bill("P2", "INV-2", 20000), bill("P3", "INV-3", 20000)]
    assert combined_payment(bills, [line("B1", "INV-1", 30000)]) == []


def test_rule_6_never_uses_one_bill_for_two_transfers():
    bills = [bill("P1", "INV-1", 10000), bill("P2", "INV-2", 20000), bill("P3", "INV-3", 15000)]
    lines = [line("B1", "INV-1", 30000), line("B2", "INV-3", 35000)]  # both would need P2
    assert combined_payment(bills, lines) == []


@pytest.mark.parametrize("seed", range(1, 6))
def test_rule_6_finds_all_eight_in_the_made_up_month(seed):
    payments, bank_lines, groups = generate(seed)
    matches, _, _ = run_rules(
        [
            Payment(p.payment_id, p.reference, p.amount_cents, p.date, p.customer_id)
            for p in payments
        ],
        bank_lines,
    )
    found = {
        (frozenset(p.payment_id for p in m.payments), m.bank_lines[0].bank_id)
        for m in matches
        if m.rule == "combined_payment"
    }
    expected = {
        (frozenset(p.payment_id for p in g.payments), g.bank_lines[0].bank_id)
        for g in groups
        if g.situation in ("two_bills_together", "three_bills_together")
    }
    assert found == expected and len(found) == 8


# --- Rule 7: reference typo ---


@pytest.mark.parametrize(
    "first, second, expected",
    [
        ("INV-123456", "INV-123956", True),  # one digit is different
        ("INV-123456", "INV-124356", True),  # 3 and 4 are swapped
        ("INV-123456", "INV-123465", True),  # the last two are swapped
        ("INV-123456", "INV-123456", False),  # the same: no typo
        ("INV-123456", "INV-129956", False),  # two digits different, not swapped
        ("INV-123456", "INV-153426", False),  # 2 and 5 are swapped, not neighbours
        ("INV-123456", "INV-214356", False),  # two swaps
        ("INV-123456", "INV-12345", False),  # one digit is missing
        ("INV-123456", "", False),
    ],
)
def test_one_typo_apart(first, second, expected):
    assert one_typo_apart(first, second) is expected
    assert one_typo_apart(second, first) is expected


def test_rule_7_finds_a_typo():
    paid, bank = payment("P1", "INV-123456"), line("B1", "INV-124356")
    [match] = reference_typo([paid], [bank])
    assert match.rule == "reference_typo"
    assert match.automatic is False
    assert match.payments == [paid]
    assert match.bank_lines == [bank]
    for expected in ("INV-123456", "INV-124356"):  # the reviewer compares them
        assert expected in match.reason


@pytest.mark.parametrize(
    "bank_day, matched",
    [
        (9, False),
        (10, True),
        (13, True),
        (14, False),
    ],
)
def test_rule_7_allows_0_to_3_days(bank_day, matched):
    paid = payment("P1", "INV-123456", day=10)
    bank = line("B1", "INV-124356", day=bank_day)
    assert len(reference_typo([paid], [bank])) == matched


def test_rule_7_refuses_a_different_amount():
    paid = payment("P1", "INV-123456", cents=10000)
    bank = line("B1", "INV-124356", cents=9999)
    assert reference_typo([paid], [bank]) == []


def test_rule_7_never_chooses_between_two_bank_lines():
    paid = payment("P1", "INV-123456")
    lines = [line("B1", "INV-124356"), line("B2", "INV-123465")]
    assert reference_typo([paid], lines) == []


def test_rule_7_never_chooses_between_two_payments():
    payments = [payment("P1", "INV-123456"), payment("P2", "INV-124365")]
    assert reference_typo(payments, [line("B1", "INV-124356")]) == []


def test_rule_7_finds_two_separate_typos():
    payments = [payment("P1", "INV-123456"), payment("P2", "INV-777123")]
    lines = [line("B1", "INV-777132"), line("B2", "INV-124356")]
    pairs = {
        (m.payments[0].payment_id, m.bank_lines[0].bank_id) for m in reference_typo(payments, lines)
    }
    assert pairs == {("P1", "B2"), ("P2", "B1")}


@pytest.mark.parametrize("seed", range(1, 6))
def test_rule_7_finds_all_fifteen_in_the_made_up_month(seed):
    payments, bank_lines, groups = generate(seed)
    matches, _, _ = run_rules(
        payments,
        bank_lines,
        rules=[
            recorded_twice,
            exact_match,
            split_payment,
            bank_fee,
            reference_typo,
        ],
    )
    found = {
        (m.payments[0].payment_id, m.bank_lines[0].bank_id)
        for m in matches
        if m.rule == "reference_typo"
    }
    expected = {
        (g.payments[0].payment_id, g.bank_lines[0].bank_id)
        for g in groups
        if g.situation == "swapped_digits"
    }
    assert found == expected and len(found) == 15
