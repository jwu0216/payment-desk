"""Checks that the scoring script notices mistakes, not only successes."""

from datetime import date
from pathlib import Path

import pytest

from app.matching import BankLine, Match, Payment
from generate_data import write_files
from score import Group, count_wrong_matches, judge, main

BACKEND = Path(__file__).resolve().parents[1] / "backend"


def match(payment_ids, bank_ids, automatic):
    day = date(2026, 9, 1)
    return Match(
        "test",
        automatic,
        [Payment(i, "INV-1", 100, day) for i in payment_ids],
        [BankLine(i, "INV-1", 100, day) for i in bank_ids],
        "Test.",
    )


def group(payment_ids, bank_ids, expected):
    return Group("test", expected, frozenset(payment_ids), frozenset(bank_ids))


@pytest.mark.parametrize(
    "found, result",
    [
        (match(["P1"], ["B1", "B2"], automatic=False), "suggested"),
        (match(["P1"], ["B1", "B2"], automatic=True), "automatic"),
        (match(["P1"], ["B1"], automatic=False), "wrong"),  # one part missing
        (match(["P1"], ["B1", "B2", "B3"], automatic=False), "wrong"),
        (match(["P9"], ["B2"], automatic=False), "wrong"),  # took one of its lines
        (match(["P9"], ["B9"], automatic=False), "not linked"),
    ],
)
def test_judge(found, result):
    assert judge(group(["P1"], ["B1", "B2"], "review"), [found]) == result


def test_wrong_matches_are_counted():
    groups = [
        group(["P1"], ["B1"], "automatic"),
        group(["P2"], ["B2"], "automatic"),
        group(["P3"], ["B3"], "review"),
    ]
    right = [match(["P1"], ["B1"], True), match(["P3"], ["B3"], False)]
    assert sum(count_wrong_matches(groups, right).values()) == 0

    crossed = [match(["P1"], ["B2"], True), match(["P2"], ["B1"], False)]
    assert count_wrong_matches(groups, crossed) == {"automatic": 1, "suggested": 1}

    # The right records, but closed without the person who should have looked.
    unchecked = [match(["P3"], ["B3"], True)]
    assert count_wrong_matches(groups, unchecked) == {"automatic": 1}


def test_report_shows_successes_and_misses(tmp_path, capsys):
    write_files(1, tmp_path)
    main(tmp_path)
    report = " ".join(capsys.readouterr().out.split())
    assert "Closed automatically: 430 of 540 payments (79.6%) Wrong: 0" in report
    assert "swapped_digits 15 0 15 0 0 15 of 15" in report
    assert "three_bills_together 3 0 3 0 0 3 of 3" in report
    assert "other_reference_style 10 0 10 0 0 10 of 10" in report
    assert "money_out 4 0 0 4 0 4 of 4" in report
    assert "missing_from_bank 10 0 0 10 0 10 of 10" in report


def test_answer_key_for_other_files_is_refused(tmp_path):
    write_files(1, tmp_path)
    key = tmp_path / "answer_key" / "answer_key.csv"
    key.write_text("situation,expected,hard,payment_ids,bank_ids\nclean,automatic,no,P1,B1\n")
    with pytest.raises(SystemExit):
        main(tmp_path)


def test_app_never_mentions_the_answer_key():
    for path in BACKEND.rglob("*.py"):
        assert "answer_key" not in path.read_text(encoding="utf-8"), path
