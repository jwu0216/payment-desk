"""Checks that the comparison treats every method fairly."""

from datetime import date

from app.matching import BankLine, Match, Payment
from compare import compare, count_closed, same_reference, take_first
from score import Group


def payment(payment_id, reference="INV-1"):
    return Payment(payment_id, reference, 100, date(2026, 9, 1))


def line(bank_id, reference="INV-1"):
    return BankLine(bank_id, reference, 100, date(2026, 9, 1))


def test_a_bank_line_is_used_only_once():
    matches = take_first([payment("P1"), payment("P2")], [line("B1")], same_reference)
    assert [(m.payments[0].payment_id, m.bank_lines[0].bank_id) for m in matches] == [("P1", "B1")]


def test_wrong_and_unchecked_are_counted_apart():
    groups = [
        Group("clean", "automatic", frozenset(["P1"]), frozenset(["B1"])),
        Group("late", "review", frozenset(["P2"]), frozenset(["B2"])),
        Group("split", "review", frozenset(["P3"]), frozenset(["B3", "B4"])),
    ]
    pairs = [("P1", "B1"), ("P2", "B2"), ("P3", "B3")]  # the last one leaves out B4
    closed = [Match("test", True, [payment(p)], [line(b)], "") for p, b in pairs]
    suggested = Match("test", False, [payment("P9")], [line("B9")], "")
    assert count_closed(groups, [*closed, suggested]) == {"closed": 3, "wrong": 1, "unchecked": 1}


def test_simpler_ways_close_more_but_make_mistakes():
    totals = compare(seeds=[1])
    rules = totals.pop("The app's rules")
    assert (rules["closed"], rules["wrong"], rules["unchecked"]) == (430, 0, 0)
    for total in totals.values():
        assert total["closed"] > 430 and total["wrong"] > 0
