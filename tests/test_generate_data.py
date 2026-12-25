"""Checks on the made-up data.

The expected numbers are typed out here, not imported from the script, so a
mistake in the script can't quietly change what the tests expect.
"""

import csv
from collections import Counter
from datetime import date

import pytest

from generate_data import cents_to_text, generate, write_files

SEEDS = range(1, 21)

# Situation: (groups in the answer key, what should happen, hard case?)
PLAN = {
    "clean": (400, "automatic", "no"),
    "late": (20, "automatic", "no"),
    "same_amount_same_day": (10, "automatic", "no"),  # 5 pairs
    "swapped_digits": (15, "review", "no"),
    "bank_fee": (10, "review", "no"),
    "split_payment": (10, "review", "no"),
    "recorded_twice": (5, "review", "no"),
    "missing_from_bank": (10, "review", "no"),
    "bank_only": (8, "review", "no"),
    "blank_reference": (8, "review", "yes"),
    "wrong_reference_and_fee": (6, "review", "yes"),
    "very_late": (6, "review", "yes"),
    "two_bills_together": (5, "review", "no"),
    "three_bills_together": (3, "review", "no"),
    "bills_blank_reference": (3, "review", "yes"),
    "other_reference_style": (10, "review", "no"),
    "money_out": (4, "ignore", "no"),
    "returned_payment": (2, "review", "no"),
}

COMPANY = "sample_data/company_records.csv"
BANK = "sample_data/bank_statement.csv"
BROKEN = "sample_data/company_records_broken.csv"
KEY = "answer_key/answer_key.csv"


def read_rows(path):
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def groups_for(seed, situation):
    _, _, groups = generate(seed)
    found = [g for g in groups if g.situation == situation]
    assert len(found) == PLAN[situation][0]
    return found


# --- The files ---


def test_same_seed_gives_identical_bytes(tmp_path):
    write_files(7, tmp_path / "first")
    write_files(7, tmp_path / "second")
    for name in (COMPANY, BANK, BROKEN, KEY):
        first = (tmp_path / "first" / name).read_bytes()
        assert first == (tmp_path / "second" / name).read_bytes()
        assert b"\r" not in first  # same line endings on every system


def test_different_seeds_give_different_data(tmp_path):
    write_files(1, tmp_path / "one")
    write_files(2, tmp_path / "two")
    for name in (COMPANY, BANK, KEY):
        assert (tmp_path / "one" / name).read_bytes() != (tmp_path / "two" / name).read_bytes()


def test_files_have_the_planned_rows_and_columns(tmp_path):
    write_files(1, tmp_path)
    company, bank = read_rows(tmp_path / COMPANY), read_rows(tmp_path / BANK)
    assert len(company) == 540
    assert len(bank) == 535
    assert list(company[0]) == [
        "payment_id",
        "reference",
        "customer_id",
        "amount",
        "date",
    ]
    assert list(bank[0]) == ["bank_id", "reference", "amount", "date", "description"]


def test_answer_key_is_apart_from_the_input_files(tmp_path):
    write_files(1, tmp_path)
    inputs = {path.name for path in (tmp_path / "sample_data").iterdir()}
    assert inputs == {
        "company_records.csv",
        "bank_statement.csv",
        "company_records_broken.csv",
    }
    for name in (COMPANY, BANK):
        text = (tmp_path / name).read_text(encoding="utf-8")
        assert not any(situation in text for situation in PLAN)


def test_answer_key_matches_the_plan_and_covers_every_row_once(tmp_path):
    write_files(1, tmp_path)
    key = read_rows(tmp_path / KEY)
    assert Counter((r["situation"], r["expected"], r["hard"]) for r in key) == {
        (name, expected, hard): count for name, (count, expected, hard) in PLAN.items()
    }
    for column, id_column, name in (
        ("payment_ids", "payment_id", COMPANY),
        ("bank_ids", "bank_id", BANK),
    ):
        in_key = [i for row in key for i in row[column].split(";") if i]
        in_file = [row[id_column] for row in read_rows(tmp_path / name)]
        assert sorted(in_key) == sorted(in_file)
        assert len(set(in_file)) == len(in_file)


# --- Money and dates ---


@pytest.mark.parametrize(
    "cents, text",
    [
        (5, "0.05"),
        (-5, "-0.05"),
        (-12345, "-123.45"),
        (150, "1.50"),
        (4999, "49.99"),
        (900000, "9000.00"),
    ],
)
def test_cents_are_written_exactly(cents, text):
    assert cents_to_text(cents) == text


@pytest.mark.parametrize("seed", SEEDS)
def test_every_row_has_whole_cents_and_a_date_in_the_month(seed):
    payments, bank_lines, _ = generate(seed)
    assert len(payments) == 540
    assert len(bank_lines) == 535
    for row in payments + bank_lines:
        assert type(row.amount_cents) is int
        assert date(2026, 9, 1) <= row.date <= date(2026, 9, 30)
    assert all(p.amount_cents > 0 for p in payments)
    assert sum(b.amount_cents < 0 for b in bank_lines) == 6  # charges and returned payments
    assert all(b.amount_cents != 0 for b in bank_lines)


# --- Each situation really is what its label says ---


def differences(group):
    """How a one-to-one group's two sides differ."""
    [payment], [line] = group.payments, group.bank_lines
    return (
        payment.reference == line.reference,
        payment.amount_cents - line.amount_cents,
        (line.date - payment.date).days,
    )


@pytest.mark.parametrize("seed", SEEDS)
def test_matching_and_late_payments(seed):
    for situation in ("clean", "same_amount_same_day"):
        for group in groups_for(seed, situation):
            assert differences(group) == (True, 0, 0)
    for situation, allowed in (("late", range(1, 4)), ("very_late", range(5, 10))):
        for group in groups_for(seed, situation):
            same_reference, missing_cents, days_late = differences(group)
            assert same_reference and missing_cents == 0 and days_late in allowed


@pytest.mark.parametrize("seed", SEEDS)
def test_same_amount_pairs_differ_only_by_reference_and_customer(seed):
    groups = groups_for(seed, "same_amount_same_day")
    for first, second in zip(groups[::2], groups[1::2], strict=True):
        [a], [b] = first.payments, second.payments
        assert (a.amount_cents, a.date) == (b.amount_cents, b.date)
        assert a.reference != b.reference
        assert a.customer_id != b.customer_id


@pytest.mark.parametrize("seed", SEEDS)
def test_wrong_and_blank_references(seed):
    for group in groups_for(seed, "swapped_digits"):
        assert differences(group) == (False, 0, 0)
        right, wrong = group.payments[0].reference, group.bank_lines[0].reference
        changed = [i for i in range(len(right)) if right[i] != wrong[i]]
        assert len(changed) == 2 and changed[1] == changed[0] + 1
        assert sorted(right) == sorted(wrong)
    for group in groups_for(seed, "blank_reference"):
        assert differences(group) == (False, 0, 0)
        assert group.bank_lines[0].reference == ""


@pytest.mark.parametrize("seed", SEEDS)
def test_fees(seed):
    for group in groups_for(seed, "bank_fee"):
        same_reference, fee, days_late = differences(group)
        assert same_reference and fee in (150, 250, 500) and days_late == 0
    for group in groups_for(seed, "wrong_reference_and_fee"):
        same_reference, fee, days_late = differences(group)
        assert not same_reference and fee in (150, 250, 500) and days_late == 0
        right, wrong = group.payments[0].reference, group.bank_lines[0].reference
        assert sum(a != b for a, b in zip(right, wrong, strict=True)) == 1


@pytest.mark.parametrize("seed", SEEDS)
def test_split_payments_add_up(seed):
    for group in groups_for(seed, "split_payment"):
        [payment], parts = group.payments, group.bank_lines
        assert len(parts) == 2
        assert sum(part.amount_cents for part in parts) == payment.amount_cents
        assert {part.reference for part in parts} == {payment.reference}


@pytest.mark.parametrize("seed", SEEDS)
def test_bills_paid_together(seed):
    for situation, size in (
        ("two_bills_together", 2),
        ("three_bills_together", 3),
        ("bills_blank_reference", 2),
    ):
        for group in groups_for(seed, situation):
            bills, [line] = group.payments, group.bank_lines
            assert len(bills) == size
            assert len({bill.customer_id for bill in bills}) == 1
            assert sum(bill.amount_cents for bill in bills) == line.amount_cents
            assert 0 <= (line.date - max(bill.date for bill in bills)).days <= 3
            if situation == "bills_blank_reference":
                assert line.reference == ""
            else:
                assert line.reference in {bill.reference for bill in bills}


@pytest.mark.parametrize("seed", SEEDS)
def test_payments_recorded_twice(seed):
    for group in groups_for(seed, "recorded_twice"):
        first, second = group.payments
        assert first.payment_id != second.payment_id
        assert (first.reference, first.customer_id, first.amount_cents, first.date) == (
            second.reference,
            second.customer_id,
            second.amount_cents,
            second.date,
        )
        assert len(group.bank_lines) == 1


@pytest.mark.parametrize("seed", SEEDS)
def test_one_sided_records(seed):
    for group in groups_for(seed, "missing_from_bank"):
        assert len(group.payments) == 1 and group.bank_lines == []
    for group in groups_for(seed, "bank_only"):
        assert group.payments == [] and len(group.bank_lines) == 1


@pytest.mark.parametrize("seed", SEEDS)
def test_unrelated_records_never_share_a_reference(seed):
    """Otherwise the answer key could be wrong by accident."""
    _, _, groups = generate(seed)
    seen = set()
    for group in groups:
        if group.situation == "returned_payment":
            continue  # this one repeats a reference on purpose
        references = {r.reference for r in group.payments + group.bank_lines} - {""}
        assert not references & seen
        seen |= references


@pytest.mark.parametrize("seed", SEEDS)
def test_references_written_in_another_style(seed):
    for group in groups_for(seed, "other_reference_style"):
        assert differences(group) == (False, 0, 0)
        digits = group.payments[0].reference.removeprefix("INV-")
        assert group.bank_lines[0].reference.endswith(digits)


@pytest.mark.parametrize("seed", SEEDS)
def test_money_going_out(seed):
    for group in groups_for(seed, "money_out"):
        [line] = group.bank_lines
        assert group.payments == [] and line.reference == "" and line.amount_cents < 0
    clean = {g.bank_lines[0].reference: g.bank_lines[0] for g in groups_for(seed, "clean")}
    for group in groups_for(seed, "returned_payment"):
        [line] = group.bank_lines
        paid = clean[line.reference]
        assert line.amount_cents == -paid.amount_cents
        assert line.date > paid.date


# --- The broken file ---


def test_broken_file_has_each_planned_problem(tmp_path):
    write_files(1, tmp_path)
    rows = read_rows(tmp_path / BROKEN)
    assert "customer_id" not in rows[0]
    assert rows[1]["date"] == "31/02/2026"
    assert rows[2]["amount"] == "1,2OO.00"  # letter O
    assert set(rows[3].values()) == {""}
    assert rows[4]["payment_id"] == rows[0]["payment_id"]
