"""Compare the matching rules with the answer key.

    python scripts/score.py

This is the only program allowed to read the answer key. The rules run first
and see only the two input files, exactly as they do in the app.
"""

import argparse
import csv
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

PROJECT_FOLDER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_FOLDER / "backend"))

from app.file_reader import read_file  # noqa: E402  (needs the line above)
from app.matching import BankLine, Match, Payment, run_rules  # noqa: E402

# What the rules did with one group of records from the answer key.
AUTOMATIC = "automatic"  # linked exactly these records and closed them
SUGGESTED = "suggested"  # linked exactly these records for a person to check
NOT_LINKED = "not linked"  # left every one of these records alone
WRONG = "wrong"  # linked them with other records, or only some of them


@dataclass(frozen=True)
class Group:
    """One row of the answer key: records that truly belong together."""

    situation: str
    expected: str  # "automatic", "review" or "ignore"
    payment_ids: frozenset[str]
    bank_ids: frozenset[str]

    @property
    def best_result(self) -> str:
        if self.expected == "automatic":
            return AUTOMATIC
        if self.payment_ids and self.bank_ids:
            return SUGGESTED
        return NOT_LINKED  # only one side exists, so there is nothing to link


def judge(group: Group, matches: list[Match]) -> str:
    """Decide what the rules did with one group."""
    for match in matches:
        payment_ids = {p.payment_id for p in match.payments}
        bank_ids = {b.bank_id for b in match.bank_lines}
        if payment_ids == group.payment_ids and bank_ids == group.bank_ids:
            return AUTOMATIC if match.automatic else SUGGESTED
        if payment_ids & group.payment_ids or bank_ids & group.bank_ids:
            return WRONG
    return NOT_LINKED


def count_wrong_matches(groups: list[Group], matches: list[Match]) -> Counter:
    """Count wrong matches, separately for automatic ones and suggestions.

    An automatic match is also wrong if a person should have seen it.
    """
    truth = {(g.payment_ids, g.bank_ids): g for g in groups}
    wrong = Counter()
    for match in matches:
        group = truth.get(
            (
                frozenset(p.payment_id for p in match.payments),
                frozenset(b.bank_id for b in match.bank_lines),
            )
        )
        if match.automatic and (group is None or group.expected != "automatic"):
            wrong[AUTOMATIC] += 1
        elif not match.automatic and group is None:
            wrong[SUGGESTED] += 1
    return wrong


def load_inputs(folder: Path) -> tuple[list[Payment], list[BankLine]]:
    rows = {}
    for kind, name in (("company", "company_records.csv"), ("bank", "bank_statement.csv")):
        result = read_file(name, (folder / "sample_data" / name).read_bytes(), kind)
        if result.errors:
            sys.exit(f"{name} has problems, so it can't be scored.")
        rows[kind] = result.rows
    payments = [
        Payment(r["payment_id"], r["reference"], r["amount_cents"], r["date"], r["customer_id"])
        for r in rows["company"]
    ]
    bank_lines = [
        BankLine(r["bank_id"], r["reference"], r["amount_cents"], r["date"]) for r in rows["bank"]
    ]
    return payments, bank_lines


def load_answer_key(folder: Path) -> list[Group]:
    path = folder / "answer_key" / "answer_key.csv"
    with path.open(encoding="utf-8", newline="") as file:
        return [
            Group(
                row["situation"],
                row["expected"],
                frozenset(filter(None, row["payment_ids"].split(";"))),
                frozenset(filter(None, row["bank_ids"].split(";"))),
            )
            for row in csv.DictReader(file)
        ]


def make_report(payments: list[Payment], groups: list[Group], matches: list[Match]) -> str:
    results = Counter((g.situation, judge(g, matches)) for g in groups)
    best = {g.situation: g.best_result for g in groups}
    totals = Counter(g.situation for g in groups)
    wrong = count_wrong_matches(groups, matches)

    columns = [AUTOMATIC, SUGGESTED, NOT_LINKED, WRONG]
    lines = [
        f"{'Situation':<26}{'Total':>6}"
        + "".join(f"{column.capitalize():>12}" for column in columns)
        + f"{'As it should':>14}"
    ]
    for situation, total in totals.items():
        lines.append(
            f"{situation:<26}{total:>6}"
            + "".join(f"{results[situation, column]:>12}" for column in columns)
            + f"{results[situation, best[situation]]:>9} of {total}"
        )

    closed = sum(len(m.payments) for m in matches if m.automatic)
    suggested = sum(not m.automatic for m in matches)
    missed = sum(g.best_result != NOT_LINKED and judge(g, matches) == NOT_LINKED for g in groups)
    lines += [
        "",
        f"Closed automatically:  {closed} of {len(payments)} payments "
        f"({closed / len(payments):.1%})",
        f"  Wrong:               {wrong[AUTOMATIC]}",
        f"Suggested to a person: {suggested}",
        f"  Wrong:               {wrong[SUGGESTED]}",
        f"Missed:                {missed} (the money arrived, but no rule linked it)",
        "",
        "All data is made up. The same people wrote the data and the rules, so",
        "expect lower scores on real records.",
    ]
    return "\n".join(lines)


def main(folder: Path) -> None:
    payments, bank_lines = load_inputs(folder)
    matches, _, _ = run_rules(payments, bank_lines)

    groups = load_answer_key(folder)
    if {i for g in groups for i in g.payment_ids} != {p.payment_id for p in payments} or {
        i for g in groups for i in g.bank_ids
    } != {b.bank_id for b in bank_lines}:
        sys.exit("The answer key belongs to different files.")
    print(make_report(payments, groups, matches))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Score the matching rules.")
    parser.add_argument(
        "--folder",
        type=Path,
        default=PROJECT_FOLDER,
        help="folder that holds sample_data and answer_key",
    )
    main(parser.parse_args().folder)
