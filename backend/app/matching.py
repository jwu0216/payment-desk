"""Matching rules. Each rule is one function that looks for one situation.

A rule receives only the records that no earlier rule has used, and returns the
matches it found. Rules don't touch the database, so they are easy to test.
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import date
from itertools import combinations


@dataclass(frozen=True)
class Payment:
    """One company record."""

    payment_id: str
    reference: str
    amount_cents: int
    date: date
    customer_id: str = ""  # only combined_payment needs it


@dataclass(frozen=True)
class BankLine:
    """One bank statement line."""

    bank_id: str
    reference: str
    amount_cents: int
    date: date


@dataclass(frozen=True)
class Match:
    """Records that a rule says belong together."""

    rule: str
    automatic: bool  # True: closed by the app. False: a person must decide.
    payments: list[Payment]
    bank_lines: list[BankLine]
    reason: str  # one sentence a reviewer can understand


# INV or INVOICE, then maybe a space or a mark, then the number. The end makes
# sure that the whole number was found: "INV-123 456" is left as it is.
INVOICE_NUMBER = re.compile(
    r"(?<![A-Z0-9])INV(?:OICE)?[ \-_#.:/]*([0-9]+)(?![A-Z0-9]|[ \-_.:/]+[0-9])"
)


def clean_reference(text: str) -> str:
    """Write a reference the usual way: "Payment inv 123456" -> "INV-123456".

    Text that doesn't hold exactly one invoice number is returned unchanged.
    """
    numbers = set(INVOICE_NUMBER.findall(text.upper()))
    return f"INV-{numbers.pop()}" if len(numbers) == 1 else text


def group_by_reference(records: list[Payment] | list[BankLine]) -> dict[str, list]:
    """Group records that share a reference."""
    groups = defaultdict(list)
    for r in records:
        groups[r.reference].append(r)
    return groups


def recorded_twice(payments: list[Payment], bank_lines: list[BankLine]) -> list[Match]:
    """Rule 1: the company recorded the same reference more than once.

    Return one Match for each repeated reference. It holds every payment with
    that reference and every bank line with that reference (there may be none).
    A person must decide, so automatic is False.
    """

    payment_refs = group_by_reference(payments)
    bankline_refs = group_by_reference(bank_lines)

    return [
        Match(
            rule="recorded_twice",
            automatic=False,
            payments=group,
            bank_lines=bankline_refs[ref],
            reason=f"Reference {ref} was recorded {len(group)} times.",
        )
        for ref, group in payment_refs.items()
        if len(group) > 1
    ]


MAX_DAYS_LATE = 3


def exact_match(payments: list[Payment], bank_lines: list[BankLine]) -> list[Match]:
    """Rule 2: one payment and one bank line agree on everything that matters.

    Return one Match for each payment where all of these are true:
    - exactly one bank line has the same reference
    - the amounts are equal
    - the bank date is 0 to MAX_DAYS_LATE days after the payment date

    This is the only rule allowed to close a payment without a person, so
    automatic is True. If anything is in doubt, leave the payment out.
    """
    bankline_refs = group_by_reference(bank_lines)

    matches = []
    for p in payments:
        lines = bankline_refs[p.reference]
        if len(lines) != 1:
            continue
        line = lines[0]
        if p.amount_cents == line.amount_cents and 0 <= (line.date - p.date).days <= MAX_DAYS_LATE:
            matches.append(
                Match(
                    rule="exact_match",
                    automatic=True,
                    payments=[p],
                    bank_lines=[line],
                    reason=(
                        f"Payment {p.payment_id} and bank line {line.bank_id} have the same "
                        f"reference ({p.reference}) and amount, and the bank date is within "
                        f"{MAX_DAYS_LATE} days of the payment date."
                    ),
                )
            )

    return matches


def split_payment(payments: list[Payment], bank_lines: list[BankLine]) -> list[Match]:
    """Rule 3: one payment reached the bank in several parts.

    Return one Match for each payment where both of these are true:
    - two or more bank lines have the same reference
    - together, those lines add up to exactly the payment amount

    The Match holds all of those bank lines. This is only a suggestion, so
    automatic is False.
    """
    bankline_refs = group_by_reference(bank_lines)

    matches = []
    for p in payments:
        lines = bankline_refs[p.reference]
        if len(lines) > 1 and p.amount_cents == sum(line.amount_cents for line in lines):
            bank_ids = [line.bank_id for line in lines]
            matches.append(
                Match(
                    rule="split_payment",
                    automatic=False,
                    payments=[p],
                    bank_lines=lines,
                    reason=(
                        f"Payment {p.payment_id} and bank lines {','.join(bank_ids)} have the same "
                        f"reference ({p.reference}) and total amount."
                    ),
                )
            )

    return matches


MAX_FEE_CENTS = 500


def bank_fee(payments: list[Payment], bank_lines: list[BankLine]) -> list[Match]:
    """Rule 4: the bank probably kept a small fee.

    Return one Match for each payment where both of these are true:
    - exactly one bank line has the same reference
    - the bank amount is lower by 1 to MAX_FEE_CENTS cents

    This is only a suggestion, so automatic is False. The reason says how much
    is missing, for example $2.50.
    """
    bankline_refs = group_by_reference(bank_lines)

    matches = []
    for p in payments:
        if len(bankline_refs[p.reference]) != 1:
            continue
        line = bankline_refs[p.reference][0]
        fee = p.amount_cents - line.amount_cents
        if 1 <= fee <= MAX_FEE_CENTS:
            matches.append(
                Match(
                    rule="bank_fee",
                    automatic=False,
                    payments=[p],
                    bank_lines=[line],
                    reason=(
                        f"Payment {p.payment_id} and bank line {line.bank_id} have the same "
                        f"reference ({p.reference}), but the bank received ${fee / 100:.2f} less. "
                        "This may be a bank fee."
                    ),
                )
            )
    return matches


MAX_DAYS_TO_SUGGEST = 30


def late_arrival(payments: list[Payment], bank_lines: list[BankLine]) -> list[Match]:
    """Rule 5: the payment reached the bank later than rule 2 allows.

    Return one Match for each payment where all of these are true:
    - exactly one bank line has the same reference
    - the amounts are equal
    - the bank date is more than MAX_DAYS_LATE days after the payment date, but
      not more than MAX_DAYS_TO_SUGGEST

    This is only a suggestion, so automatic is False. It runs before the typo
    rule because a reference that is exactly right is stronger evidence than
    one that is nearly right.
    """
    bankline_refs = group_by_reference(bank_lines)

    matches = []
    for p in payments:
        lines = bankline_refs[p.reference]
        if len(lines) != 1:
            continue
        line = lines[0]
        days_late = (line.date - p.date).days
        if p.amount_cents == line.amount_cents and MAX_DAYS_LATE < days_late <= MAX_DAYS_TO_SUGGEST:
            matches.append(
                Match(
                    rule="late_arrival",
                    automatic=False,
                    payments=[p],
                    bank_lines=[line],
                    reason=(
                        f"Payment {p.payment_id} and bank line {line.bank_id} have the same "
                        f"reference ({p.reference}) and amount, but the money arrived "
                        f"{days_late} days after the payment date."
                    ),
                )
            )
    return matches


MAX_BILLS = 4


def combined_payment(payments: list[Payment], bank_lines: list[BankLine]) -> list[Match]:
    """Rule 6: a customer paid several bills with one transfer.

    The bank line carries the reference of one bill. It fits that bill together
    with 1 to MAX_BILLS - 1 others when all of these are true:
    - no other bank line has the same reference
    - every bill belongs to the same customer
    - the bank date is 0 to MAX_DAYS_TO_SUGGEST days after the date of each bill
    - together, the bills add up to exactly the bank amount

    Return one Match for each bank line that fits only one set of bills, unless
    another bank line fits one of those bills too. This is only a suggestion,
    so automatic is False.
    """
    payment_refs = group_by_reference(payments)
    bankline_refs = group_by_reference(bank_lines)

    fits = []
    for line in bank_lines:
        named = payment_refs[line.reference]
        if len(named) != 1 or len(bankline_refs[line.reference]) != 1:
            continue
        first = named[0]
        if not first.customer_id or not _arrived_in_time(first, line):
            continue
        others = [
            p
            for p in payments
            if p.customer_id == first.customer_id and p != first and _arrived_in_time(p, line)
        ]
        for size in range(1, MAX_BILLS):
            for rest in combinations(others, size):
                bills = [first, *rest]
                if sum(p.amount_cents for p in bills) == line.amount_cents:
                    fits.append((bills, line))

    payment_counts = Counter(p.payment_id for bills, line in fits for p in bills)
    bank_counts = Counter(line.bank_id for bills, line in fits)
    return [
        Match(
            rule="combined_payment",
            automatic=False,
            payments=bills,
            bank_lines=[line],
            reason=(
                f"Bank line {line.bank_id} has the reference of {bills[0].payment_id} "
                f"({line.reference}) but a larger amount. It equals the total of "
                f"{', '.join(p.payment_id for p in bills)}, all from customer "
                f"{bills[0].customer_id}."
            ),
        )
        for bills, line in fits
        if bank_counts[line.bank_id] == 1 and all(payment_counts[p.payment_id] == 1 for p in bills)
    ]


def _arrived_in_time(payment: Payment, line: BankLine) -> bool:
    return 0 <= (line.date - payment.date).days <= MAX_DAYS_TO_SUGGEST


def one_typo_apart(first: str, second: str) -> bool:
    """Is one small typing mistake enough to turn one reference into the other?

    True when the two have the same length and either:
    - exactly one character is different, or
    - exactly two neighbouring characters are swapped
    """
    if len(first) != len(second):
        return False

    different = [i for i in range(len(first)) if first[i] != second[i]]
    if len(different) == 1:
        return True
    if len(different) == 2:
        i, j = different
        return j == i + 1 and first[i] == second[j] and first[j] == second[i]
    return False


def reference_typo(payments: list[Payment], bank_lines: list[BankLine]) -> list[Match]:
    """Rule 7: the reference was probably typed wrong.

    A payment and a bank line fit each other when all of these are true:
    - the amounts are equal
    - the bank date is 0 to MAX_DAYS_LATE days after the payment date
    - the references are one typo apart

    Return one Match for each pair that fit each other and nothing else. If a
    payment fits two bank lines, or a bank line fits two payments, leave them
    all out. This is only a suggestion, so automatic is False.
    """
    pairs = []
    for p in payments:
        for b in bank_lines:
            if (
                p.amount_cents == b.amount_cents
                and 0 <= (b.date - p.date).days <= MAX_DAYS_LATE
                and one_typo_apart(p.reference, b.reference)
            ):
                pairs.append((p, b))

    payment_counts = Counter(p.payment_id for p, b in pairs)
    bank_counts = Counter(b.bank_id for p, b in pairs)
    unique_pairs = []
    for payment, bank in pairs:
        if payment_counts[payment.payment_id] == 1 and bank_counts[bank.bank_id] == 1:
            unique_pairs.append((payment, bank))

    return [
        Match(
            rule="reference_typo",
            automatic=False,
            payments=[payment],
            bank_lines=[bank],
            reason=(
                f"References {payment.reference} and {bank.reference} differ by one small typo. "
                f"The amounts are equal, and the bank date is within {MAX_DAYS_LATE} days of the "
                "payment date."
            ),
        )
        for payment, bank in unique_pairs
    ]


def check_for_repeats(match: Match, used_before: dict[str, list[str]]) -> Match:
    """Warn the reviewer when a reference in this match was used before.

    The bill may have been recorded or paid twice, in files imported at
    different times. An automatic match then goes to a person instead.
    """
    references = {record.reference for record in [*match.payments, *match.bank_lines]}
    warnings = [
        repeat_warning(reference, used_before[reference])
        for reference in sorted(references)
        if reference in used_before
    ]
    if not warnings:
        return match
    return replace(
        match,
        rule="used_before" if match.automatic else match.rule,
        automatic=False,
        reason=" ".join([match.reason, *warnings]),
    )


def repeat_warning(reference: str, record_ids: list[str]) -> str:
    return (
        f"Reference {reference} was used before by {', '.join(record_ids)}, "
        "so check that this isn't a duplicate."
    )


def restore_references(
    match: Match, payments: dict[str, Payment], bank_lines: dict[str, BankLine]
) -> Match:
    """Put back the references as they were written, and mention any that differ.

    An automatic match then goes to a person, because the app had to interpret
    the text to find it.
    """
    originals = [payments[p.payment_id] for p in match.payments]
    original_lines = [bank_lines[b.bank_id] for b in match.bank_lines]
    notes = [
        f'{record_id} has the reference written as "{reference}".'
        for record_id, reference in [
            *((p.payment_id, p.reference) for p in originals),
            *((b.bank_id, b.reference) for b in original_lines),
        ]
        if reference != clean_reference(reference)
    ]
    return replace(
        match,
        rule="reference_style" if notes and match.automatic else match.rule,
        automatic=match.automatic and not notes,
        payments=originals,
        bank_lines=original_lines,
        reason=" ".join([match.reason, *notes]),
    )


# The order matters: a record used by one rule is not offered to the next.
RULES = [
    recorded_twice,
    exact_match,
    split_payment,
    bank_fee,
    late_arrival,
    combined_payment,
    reference_typo,
]


def run_rules(
    payments: list[Payment],
    bank_lines: list[BankLine],
    rules=RULES,
    used_before: dict[str, list[str]] | None = None,
) -> tuple[list[Match], list[Payment], list[BankLine]]:
    """Run each rule in turn. Return the matches, then the records left over.

    The rules see only records that are still waiting. `used_before` tells which
    references were already used by earlier records, and by which ones.

    The rules get every reference written the usual way. Money going out can't
    pay a bill, so those bank lines are left out completely.
    """
    all_payments = {p.payment_id: p for p in payments}
    all_lines = {b.bank_id: b for b in bank_lines if b.amount_cents > 0}
    payments = [replace(p, reference=clean_reference(p.reference)) for p in all_payments.values()]
    bank_lines = [replace(b, reference=clean_reference(b.reference)) for b in all_lines.values()]
    matches = []
    for rule in rules:
        found = rule(payments, bank_lines)
        matches.extend(found)
        used_payments = {p.payment_id for match in found for p in match.payments}
        used_lines = {b.bank_id for match in found for b in match.bank_lines}
        payments = [p for p in payments if p.payment_id not in used_payments]
        bank_lines = [b for b in bank_lines if b.bank_id not in used_lines]
    matches = [
        restore_references(check_for_repeats(match, used_before or {}), all_payments, all_lines)
        for match in matches
    ]
    return (
        matches,
        [all_payments[p.payment_id] for p in payments],
        [all_lines[b.bank_id] for b in bank_lines],
    )
