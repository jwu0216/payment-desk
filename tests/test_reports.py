"""Checks that the results are right, and that the export agrees with the database."""

import io
from datetime import date

import pytest
from openpyxl import load_workbook
from sqlalchemy import text

from app.cases import decide_case, find_candidates, link_cases, list_cases
from app.importer import import_file
from app.reports import get_summary, make_export
from app.runs import run_matching
from generate_data import write_files


@pytest.fixture
def month(engine, tmp_path):
    """The whole sample month, matched, with one decision of every kind."""
    write_files(1, tmp_path)
    for name, kind in (("company_records.csv", "company"), ("bank_statement.csv", "bank")):
        import_file(engine, name, (tmp_path / "sample_data" / name).read_bytes(), kind)
    run_matching(engine, spot_check_share=0)

    def first(case_type):
        return list_cases(engine, case_type=case_type)["cases"][0]["id"]

    decide_case(engine, first("bank_fee"), "approve", "Amy", "=1+1")
    decide_case(engine, first("split_payment"), "approve", "Amy", "Both parts seen.")
    decide_case(engine, first("reference_typo"), "reject", "Amy", "Different customers.")
    waiting = first("unmatched_payment")
    link_cases(
        engine, waiting, [find_candidates(engine, waiting)[0]["case_id"]], "Ben", "Same amount."
    )
    decide_case(engine, first("unmatched_bank_line"), "resolve", "Ben", "A refund.\x01")
    return engine


def results(engine):
    return {(r["side"], r["result"]): r["records"] for r in get_summary(engine)["results"]}


def sheet_rows(content, name):
    header, *rows = load_workbook(io.BytesIO(content))[name].iter_rows(values_only=True)
    return [dict(zip(header, row, strict=True)) for row in rows]


def database_totals(engine):
    """Straight from the imported records, without the view the reports use."""
    with engine.connect() as connection:
        return {
            side: tuple(
                connection.execute(text(f"SELECT count(*), sum(amount_cents) FROM {table}")).one()
            )
            for side, table in (("company", "ledger_payments"), ("bank", "bank_lines"))
        }


def test_every_record_has_one_result(month):
    assert results(month) == {
        ("company", "automatic"): 430,
        ("company", "reviewed"): 3,  # the fee, the split payment and the link
        ("company", "waiting"): 107,
        ("bank", "automatic"): 430,
        ("bank", "reviewed"): 4,  # the split payment has two bank lines
        ("bank", "closed"): 1,
        ("bank", "money_out"): 4,
        ("bank", "waiting"): 96,  # two of them are returned payments
    }


def test_export_totals_equal_the_database(month):
    content = make_export(month)
    totals = database_totals(month)
    summary = sheet_rows(content, "Summary")
    for side, name in (("company", "Company records"), ("bank", "Bank statement")):
        rows = sheet_rows(content, name)
        cents = sum(round(row["Amount (CAD)"] * 100) for row in rows)
        assert (len(rows), cents) == totals[side]

        part = [row for row in summary if row["Side"] == side.capitalize()]
        cents = sum(round(row["Amount (CAD)"] * 100) for row in part)
        assert (sum(row["Records"] for row in part), cents) == totals[side]


def test_export_shows_who_decided_and_why(month):
    rows = sheet_rows(make_export(month), "Company records")
    [fee] = [r for r in rows if r["Rule"] == "bank_fee" and r["Last decision"]]
    assert (fee["Result"], fee["Decided by"]) == ("Matched by a person", "Amy")
    assert isinstance(fee["Amount (CAD)"], float | int)
    assert fee["Date"].date() >= date(2026, 9, 1)
    [rejected] = [r for r in rows if r["Last decision"] == "reject"]
    assert (rejected["Result"], rejected["Rule"]) == ("Waiting", None)


def test_export_never_runs_text_as_a_formula(month):
    sheet = load_workbook(io.BytesIO(make_export(month)))["Company records"]
    [note] = [c for row in sheet.iter_rows() for c in row if c.value == "=1+1"]
    assert note.data_type == "s"


def test_open_cases_agree_with_the_queue(month):
    open_cases = get_summary(month)["open_cases"]
    assert sum(row["cases"] for row in open_cases) == list_cases(month)["total"]
    for row in open_cases:
        cases = list_cases(month, case_type=row["type"], limit=200)["cases"]
        assert row["cases"] == len(cases)
        assert row["amount_cents"] == sum(case["amount_cents"] for case in cases)
        assert row["oldest"] == cases[0]["date"]


def test_spot_checks_count_the_wrong_ones(engine):
    company = "payment_id,reference,customer_id,amount,date\n"
    bank = "bank_id,reference,amount,date,description\n"
    for i in range(3):
        company += f"P{i},INV-{i},C1,10.00,2026-09-01\n"
        bank += f"B{i},INV-{i},10.00,2026-09-01,WIRE\n"
    import_file(engine, "c.csv", company.encode(), "company")
    import_file(engine, "b.csv", bank.encode(), "bank")
    run_matching(engine, spot_check_share=1)
    right, wrong, _ = (case["id"] for case in list_cases(engine)["cases"])
    decide_case(engine, right, "approve", "Amy", "Fine.")
    decide_case(engine, wrong, "reject", "Amy", "Not the same payment.")

    assert get_summary(engine)["spot_checks"] == {"checked": 2, "wrong": 1, "waiting": 1}
    # Confirmed and unchecked matches are automatic. The wrong one waits again.
    assert results(engine)["company", "automatic"] == 2
    assert results(engine)["company", "waiting"] == 1


def import_repeat(engine, bank_row):
    """P2 repeats P1. Approving the case confirms it."""
    company = "payment_id,reference,customer_id,amount,date\n"
    company += "P1,INV-1,C1,100.00,2026-09-01\nP2,INV-1,C1,100.00,2026-09-01\n"
    bank = f"bank_id,reference,amount,date,description\n{bank_row}\n"
    import_file(engine, "c.csv", company.encode(), "company")
    import_file(engine, "b.csv", bank.encode(), "bank")
    run_matching(engine)
    [case] = list_cases(engine, case_type="recorded_twice")["cases"]
    decide_case(engine, case["id"], "approve", "Amy", "Entered twice.")


def test_a_confirmed_repeat_is_not_counted_as_paid(engine):
    import_repeat(engine, "B1,INV-1,100.00,2026-09-01,WIRE")
    rows = get_summary(engine)["results"]
    assert {(r["side"], r["result"]): r["amount_cents"] for r in rows} == {
        ("company", "reviewed"): 10000,
        ("company", "duplicate"): 10000,
        ("bank", "reviewed"): 10000,
    }
    names = {
        r["Payment ID"]: r["Result"] for r in sheet_rows(make_export(engine), "Company records")
    }
    assert names == {"P1": "Matched by a person", "P2": "Recorded twice"}


def test_a_confirmed_repeat_without_money_keeps_waiting(engine):
    import_repeat(engine, "B1,,100.00,2026-09-01,WIRE")
    assert results(engine)["company", "waiting"] == 1
    assert results(engine)["company", "duplicate"] == 1

    [case] = list_cases(engine, case_type="unmatched_payment")["cases"]
    line = find_candidates(engine, case["id"])[0]
    link_cases(engine, case["id"], [line["case_id"]], "Amy", "No reference, same amount.")
    assert results(engine) == {
        ("company", "reviewed"): 1,
        ("company", "duplicate"): 1,
        ("bank", "reviewed"): 1,
    }


def test_empty_database(engine):
    assert get_summary(engine) == {
        "results": [],
        "open_cases": [],
        "spot_checks": {"checked": 0, "wrong": 0, "waiting": 0},
    }
    assert sheet_rows(make_export(engine), "Company records") == []
