"""Compare the app's rules with simpler ways to match payments.

    python scripts/compare.py

Each simpler way closes a payment with the first free bank line that fits. The
records are the 20 made-up months that the README reports on.
"""

from collections import Counter
from collections.abc import Callable

# score comes first: it also makes the app's own code available to import.
from score import AUTOMATIC, Group, count_wrong_matches  # isort: skip
from app.matching import MAX_DAYS_LATE, BankLine, Match, Payment, run_rules
from generate_data import generate

SEEDS = range(301, 321)


def same_amount_and_date(payment: Payment, line: BankLine) -> bool:
    days_late = (line.date - payment.date).days
    return payment.amount_cents == line.amount_cents and 0 <= days_late <= MAX_DAYS_LATE


def same_reference(payment: Payment, line: BankLine) -> bool:
    return payment.reference == line.reference


def same_reference_and_amount(payment: Payment, line: BankLine) -> bool:
    return same_reference(payment, line) and payment.amount_cents == line.amount_cents


def take_first(
    payments: list[Payment],
    bank_lines: list[BankLine],
    fits: Callable[[Payment, BankLine], bool],
) -> list[Match]:
    """Close every payment with the first bank line that fits and is still free."""
    matches, free = [], [line for line in bank_lines if line.amount_cents > 0]
    for payment in payments:
        line = next((line for line in free if fits(payment, line)), None)
        if line is not None:
            free.remove(line)
            matches.append(Match("simple", True, [payment], [line], "The first one that fits."))
    return matches


def app_rules(payments: list[Payment], bank_lines: list[BankLine]) -> list[Match]:
    matches, _, _ = run_rules(payments, bank_lines)
    return matches


METHODS = {
    "Same amount, 0 to 3 days later": lambda p, b: take_first(p, b, same_amount_and_date),
    "Same reference": lambda p, b: take_first(p, b, same_reference),
    "Same reference and amount": lambda p, b: take_first(p, b, same_reference_and_amount),
    "The app's rules": app_rules,
}


def count_closed(groups: list[Group], matches: list[Match]) -> Counter:
    """Count what was closed without a person, and what was wrong with it.

    wrong:     linked records that don't belong together, or left some out
    unchecked: linked the right records, but the answer key wants a person to look
    """
    closed = [match for match in matches if match.automatic]
    records = {(g.payment_ids, g.bank_ids) for g in groups}
    wrong = sum(
        (
            frozenset(p.payment_id for p in match.payments),
            frozenset(b.bank_id for b in match.bank_lines),
        )
        not in records
        for match in closed
    )
    unchecked = count_wrong_matches(groups, closed)[AUTOMATIC] - wrong
    return Counter(closed=len(closed), wrong=wrong, unchecked=unchecked)


def compare(seeds=SEEDS) -> dict[str, Counter]:
    totals = {name: Counter() for name in METHODS}
    for seed in seeds:
        payments, bank_lines, made = generate(seed)
        groups = [
            Group(
                g.situation,
                g.expected,
                frozenset(p.payment_id for p in g.payments),
                frozenset(b.bank_id for b in g.bank_lines),
            )
            for g in made
        ]
        for name, method in METHODS.items():
            totals[name] += count_closed(groups, method(payments, bank_lines))
    return totals


if __name__ == "__main__":
    print(f"{'Closed without a person when':<32}{'Closed':>8}{'Wrong':>8}{'Unchecked':>11}")
    for name, total in compare().items():
        print(f"{name:<32}{total['closed']:>8}{total['wrong']:>8}{total['unchecked']:>11}")
    print("\nWrong: records that don't belong together, or only some of those that do.")
    print("Unchecked: the right records, but a person should have looked first.")
