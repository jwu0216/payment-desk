"""Create made-up payment data for the payment desk. Nothing here is real.

Run from the project folder:

    python scripts/generate_data.py --seed 1

Files the app may read:
    sample_data/company_records.csv
    sample_data/bank_statement.csv
    sample_data/company_records_broken.csv   (for testing import errors)

File the app must never read (only the scoring script does):
    answer_key/answer_key.csv

Money is held as a whole number of cents. It becomes text such as "1234.56"
only when a file is written.
"""

import argparse
import csv
import random
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

FIRST_DAY = date(2026, 9, 1)
LAST_DAY = date(2026, 9, 30)

# Many customers pay the same round prices, so an amount alone proves little.
COMMON_AMOUNTS_CENTS = [4999, 9900, 12500, 25000, 50000]
FEES_CENTS = [150, 250, 500]
CUSTOMERS = [f"C{number:03d}" for number in range(1, 81)]
DESCRIPTIONS = ["E-TRANSFER", "WIRE TRANSFER", "DIRECT DEPOSIT", "BILL PAYMENT"]
CHARGES = ["SERVICE CHARGE", "WIRE FEE", "PAYROLL", "RENT"]

COMPANY_COLUMNS = ["payment_id", "reference", "customer_id", "amount", "date"]
BANK_COLUMNS = ["bank_id", "reference", "amount", "date", "description"]
KEY_COLUMNS = ["situation", "expected", "hard", "payment_ids", "bank_ids"]


@dataclass
class Payment:
    """One row in the company's records."""

    reference: str
    customer_id: str
    amount_cents: int
    date: date
    payment_id: str = ""  # filled in by assign_ids


@dataclass
class BankLine:
    """One row on the bank statement."""

    reference: str
    amount_cents: int
    date: date
    description: str
    bank_id: str = ""  # filled in by assign_ids


@dataclass
class Group:
    """Records that truly belong together: one row of the answer key."""

    situation: str
    expected: str  # "automatic", "review", or "ignore" when nobody needs to act
    hard: bool
    payments: list[Payment]
    bank_lines: list[BankLine]


class DataMaker:
    """Builds every situation from one seeded source of random numbers."""

    def __init__(self, seed: int):
        self.random = random.Random(seed)
        self.used_references: set[str] = set()

    # --- Building blocks ---

    def new_reference(self) -> str:
        while True:
            reference = f"INV-{self.random.randint(100000, 999999)}"
            if reference not in self.used_references:
                self.used_references.add(reference)
                return reference

    def new_payment(self, latest_bank_delay: int = 0) -> Payment:
        """Make a payment early enough for its bank line to fall in the month."""
        if self.random.random() < 0.3:
            amount_cents = self.random.choice(COMMON_AMOUNTS_CENTS)
        else:
            amount_cents = self.random.randint(1500, 900000)
        last_offset = (LAST_DAY - FIRST_DAY).days - latest_bank_delay
        return Payment(
            reference=self.new_reference(),
            customer_id=self.random.choice(CUSTOMERS),
            amount_cents=amount_cents,
            date=FIRST_DAY + timedelta(days=self.random.randint(0, last_offset)),
        )

    def bank_line_for(self, payment: Payment, days_late: int = 0) -> BankLine:
        """Make the bank line that agrees with a payment."""
        return BankLine(
            reference=payment.reference,
            amount_cents=payment.amount_cents,
            date=payment.date + timedelta(days=days_late),
            description=self.random.choice(DESCRIPTIONS),
        )

    def swap_two_digits(self, reference: str) -> str | None:
        """Swap two neighbouring digits, e.g. INV-123456 -> INV-124356.

        Returns None if every swap gives the same reference or one in use.
        """
        options = []
        for i in range(4, 9):  # positions 4 to 9 are the digits
            swapped = reference[:i] + reference[i + 1] + reference[i] + reference[i + 2 :]
            if swapped not in self.used_references:
                options.append(swapped)
        if not options:
            return None
        changed = self.random.choice(options)
        self.used_references.add(changed)
        return changed

    def change_one_digit(self, reference: str) -> str:
        """Replace one digit with a different one, e.g. INV-123456 -> INV-123956."""
        while True:
            i = self.random.randint(4, 9)
            changed = reference[:i] + self.random.choice("0123456789") + reference[i + 1 :]
            if changed not in self.used_references:
                self.used_references.add(changed)
                return changed

    # --- One method per situation. Each returns (payments, bank lines). ---

    def clean(self):
        payment = self.new_payment()
        return [payment], [self.bank_line_for(payment)]

    def late(self):
        payment = self.new_payment(latest_bank_delay=3)
        return [payment], [self.bank_line_for(payment, self.random.randint(1, 3))]

    def swapped_digits(self):
        while True:
            payment = self.new_payment()
            changed = self.swap_two_digits(payment.reference)
            if changed is not None:  # None is rare, e.g. INV-111111
                break
        line = self.bank_line_for(payment)
        line.reference = changed
        return [payment], [line]

    def bank_fee(self):
        payment = self.new_payment()
        line = self.bank_line_for(payment)
        line.amount_cents -= self.random.choice(FEES_CENTS)
        return [payment], [line]

    def split_payment(self):
        payment = self.new_payment(latest_bank_delay=3)
        first = self.bank_line_for(payment)
        second = self.bank_line_for(payment, self.random.randint(1, 3))
        # Subtracting, rather than taking two percentages, means the two parts
        # always add up to the full amount with no lost cent.
        first.amount_cents = payment.amount_cents * self.random.randint(30, 70) // 100
        second.amount_cents = payment.amount_cents - first.amount_cents
        return [payment], [first, second]

    def recorded_twice(self):
        payment = self.new_payment()
        copy = Payment(payment.reference, payment.customer_id, payment.amount_cents, payment.date)
        return [payment, copy], [self.bank_line_for(payment)]

    def missing_from_bank(self):
        return [self.new_payment()], []

    def bank_only(self):
        return [], [self.bank_line_for(self.new_payment())]

    def blank_reference(self):
        payment = self.new_payment()
        line = self.bank_line_for(payment)
        line.reference = ""
        return [payment], [line]

    def wrong_reference_and_fee(self):
        payment = self.new_payment()
        line = self.bank_line_for(payment)
        line.reference = self.change_one_digit(payment.reference)
        line.amount_cents -= self.random.choice(FEES_CENTS)
        return [payment], [line]

    def very_late(self):
        payment = self.new_payment(latest_bank_delay=9)
        return [payment], [self.bank_line_for(payment, self.random.randint(5, 9))]

    def bills_paid_together(self, count: int):
        """One transfer pays several bills. It carries the reference of one."""
        customer_id = self.random.choice(CUSTOMERS)
        bills = [self.new_payment(latest_bank_delay=3) for _ in range(count)]
        for bill in bills:
            bill.customer_id = customer_id
        line = self.bank_line_for(self.random.choice(bills))
        line.amount_cents = sum(bill.amount_cents for bill in bills)
        latest = max(bill.date for bill in bills)
        line.date = latest + timedelta(days=self.random.randint(0, 3))
        return bills, [line]

    def two_bills_together(self):
        return self.bills_paid_together(2)

    def three_bills_together(self):
        return self.bills_paid_together(3)

    def bills_blank_reference(self):
        bills, [line] = self.bills_paid_together(2)
        line.reference = ""
        return bills, [line]

    def other_reference_style(self):
        """The right reference, but not written the way the company writes it."""
        payment = self.new_payment()
        line = self.bank_line_for(payment)
        number = payment.reference.removeprefix("INV-")
        line.reference = self.random.choice(
            [f"inv-{number}", f"INV{number}", f"INV {number}", f"Payment INV-{number}"]
        )
        return [payment], [line]

    def money_out(self):
        """The company pays someone, or the bank takes a charge."""
        day = FIRST_DAY + timedelta(days=self.random.randint(0, (LAST_DAY - FIRST_DAY).days))
        cents = self.random.randint(500, 300000)
        return [], [BankLine("", -cents, day, self.random.choice(CHARGES))]

    # --- The whole month ---

    def returned_payments(self, clean: list[Group], count: int) -> list[Group]:
        """The money of a payment that matched leaves the account again."""
        early = [g for g in clean if g.bank_lines[0].date <= LAST_DAY - timedelta(days=5)]
        returned = []
        for group in self.random.sample(early, count):
            [paid] = group.bank_lines
            day = paid.date + timedelta(days=self.random.randint(1, 5))
            line = BankLine(paid.reference, -paid.amount_cents, day, "RETURNED PAYMENT")
            returned.append(Group("returned_payment", "review", False, [], [line]))
        return returned

    def same_amount_same_day_pair(self) -> list[Group]:
        """Two separate payments that only their references can tell apart."""
        first = self.new_payment()
        second = Payment(
            reference=self.new_reference(),
            customer_id=self.random.choice([c for c in CUSTOMERS if c != first.customer_id]),
            amount_cents=first.amount_cents,
            date=first.date,
        )
        return [
            Group(
                "same_amount_same_day", "automatic", False, [payment], [self.bank_line_for(payment)]
            )
            for payment in (first, second)
        ]

    def make_month(self) -> list[Group]:
        # Situation, how many, what should happen, hard case?
        plan = [
            (self.clean, 400, "automatic", False),
            (self.late, 20, "automatic", False),
            (self.swapped_digits, 15, "review", False),
            (self.bank_fee, 10, "review", False),
            (self.split_payment, 10, "review", False),
            (self.recorded_twice, 5, "review", False),
            (self.missing_from_bank, 10, "review", False),
            (self.bank_only, 8, "review", False),
            (self.blank_reference, 8, "review", True),
            (self.wrong_reference_and_fee, 6, "review", True),
            (self.very_late, 6, "review", True),
            (self.two_bills_together, 5, "review", False),
            (self.three_bills_together, 3, "review", False),
            (self.bills_blank_reference, 3, "review", True),
            (self.other_reference_style, 10, "review", False),
            (self.money_out, 4, "ignore", False),
        ]
        groups = []
        for make, count, expected, hard in plan:
            for _ in range(count):
                payments, bank_lines = make()
                groups.append(Group(make.__name__, expected, hard, payments, bank_lines))
        for _ in range(5):
            groups.extend(self.same_amount_same_day_pair())
        clean = [group for group in groups if group.situation == "clean"]
        groups.extend(self.returned_payments(clean, 2))
        return groups

    def assign_ids(self, groups: list[Group]) -> tuple[list[Payment], list[BankLine]]:
        """Put each file in date order and number it.

        Records are shuffled first, so neither the order nor the IDs give away
        which situation a row came from or which rows belong together.
        """
        payments = [p for group in groups for p in group.payments]
        bank_lines = [b for group in groups for b in group.bank_lines]
        for rows in (payments, bank_lines):
            self.random.shuffle(rows)
            rows.sort(key=lambda row: row.date)  # keeps the shuffle within a day
        for number, payment in enumerate(payments, start=1):
            payment.payment_id = f"P{number:04d}"
        for number, line in enumerate(bank_lines, start=1):
            line.bank_id = f"B{number:04d}"
        return payments, bank_lines


def generate(seed: int) -> tuple[list[Payment], list[BankLine], list[Group]]:
    """Return the company records, the bank statement and the true groups."""
    maker = DataMaker(seed)
    groups = maker.make_month()
    payments, bank_lines = maker.assign_ids(groups)
    return payments, bank_lines, groups


def cents_to_text(cents: int) -> str:
    """Write cents as dollars without using a decimal number: 5 -> "0.05"."""
    sign = "-" if cents < 0 else ""
    return f"{sign}{abs(cents) // 100}.{abs(cents) % 100:02d}"


def write_csv(path: Path, columns: list[str], rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Fixing the encoding and line endings keeps the bytes the same on Windows,
    # Mac and Linux.
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)


# The customer_id column is missing. The other columns are all there, so an
# importer can report the missing column and still check every row.
BROKEN_COLUMNS = ["payment_id", "reference", "amount", "date"]
BROKEN_ROWS = [
    ["P0001", "INV-200001", "125.00", "2026-09-01"],  # good
    ["P0002", "INV-200002", "80.00", "31/02/2026"],  # no such date
    ["P0003", "INV-200003", "1,2OO.00", "2026-09-03"],  # letter O, not zero
    ["", "", "", ""],  # empty row
    ["P0001", "INV-200004", "45.10", "2026-09-04"],  # P0001 again
    ["P0005", "INV-200005", "310.25", "2026-09-05"],  # good
]


def write_files(seed: int, folder: Path) -> None:
    payments, bank_lines, groups = generate(seed)
    write_csv(
        folder / "sample_data" / "company_records.csv",
        COMPANY_COLUMNS,
        [
            [
                p.payment_id,
                p.reference,
                p.customer_id,
                cents_to_text(p.amount_cents),
                p.date.isoformat(),
            ]
            for p in payments
        ],
    )
    write_csv(
        folder / "sample_data" / "bank_statement.csv",
        BANK_COLUMNS,
        [
            [
                b.bank_id,
                b.reference,
                cents_to_text(b.amount_cents),
                b.date.isoformat(),
                b.description,
            ]
            for b in bank_lines
        ],
    )
    write_csv(
        folder / "sample_data" / "company_records_broken.csv",
        BROKEN_COLUMNS,
        BROKEN_ROWS,
    )
    write_csv(
        folder / "answer_key" / "answer_key.csv",
        KEY_COLUMNS,
        [
            [
                g.situation,
                g.expected,
                "yes" if g.hard else "no",
                ";".join(p.payment_id for p in g.payments),
                ";".join(b.bank_id for b in g.bank_lines),
            ]
            for g in groups
        ],
    )
    print(f"Seed {seed}: {len(payments)} company records, {len(bank_lines)} bank lines")
    print(f"Files are in {folder / 'sample_data'} and {folder / 'answer_key'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Create made-up payment data.")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--out", type=Path, default=Path("."), help="output folder")
    arguments = parser.parse_args()
    write_files(arguments.seed, arguments.out)
