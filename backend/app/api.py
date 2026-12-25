"""The web API. It checks requests and passes the work to the other modules.

    .venv/Scripts/uvicorn app.api:app --app-dir backend

Then open http://127.0.0.1:8000/docs to try it. There are no logins yet, so it
must only run on your own computer.
"""

from contextlib import contextmanager
from datetime import date, datetime
from functools import lru_cache
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Form, HTTPException, Path, Query, Response, UploadFile
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import Engine, text

from app import demo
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
from app.database import connect
from app.importer import import_file
from app.reports import get_summary, make_export
from app.runs import NothingToMatch, run_matching

MAX_FILE_BYTES = 10 * 1024 * 1024

app = FastAPI(title="Payment desk")
app.add_middleware(demo.DemoGuard)  # does nothing unless demo mode is on


@lru_cache  # connect once, then share it between requests
def get_engine() -> Engine:
    return connect()


Database = Annotated[Engine, Depends(get_engine)]
Id = Annotated[int, Path(ge=1, le=2**63 - 1)]  # the largest id PostgreSQL can hold


def required_text(max_length: int) -> StringConstraints:
    """Text that can't be empty or only spaces. PostgreSQL can't store \\x00."""
    return StringConstraints(
        strip_whitespace=True, min_length=1, max_length=max_length, pattern=r"^[^\x00]*$"
    )


# --- What goes in and what comes out ---


class ImportProblem(BaseModel):
    row_number: int | None
    column: str | None
    problem: str


class ImportSummary(BaseModel):
    import_id: int
    status: Literal["loaded", "refused"]
    row_count: int
    errors: list[ImportProblem]


class RunSummary(BaseModel):
    automatic: int
    spot_checks: int
    suggested: int
    unmatched_payments: int
    unmatched_bank_lines: int
    returned_payments: int


class CaseSummary(BaseModel):
    id: int
    type: str
    status: str
    opened_at: datetime
    amount_cents: int
    date: date


class CasePage(BaseModel):
    total: int
    cases: list[CaseSummary]


class PaymentRecord(BaseModel):
    payment_id: str
    reference: str
    customer_id: str
    amount_cents: int
    date: date


class BankRecord(BaseModel):
    bank_id: str
    reference: str
    amount_cents: int
    date: date
    description: str


class CaseEvent(BaseModel):
    action: str
    old_status: str | None
    new_status: str
    actor: str
    note: str
    created_at: datetime


class CaseDetail(BaseModel):
    id: int
    type: str
    status: str
    opened_at: datetime
    rule: str | None
    reason: str | None
    match_status: str | None
    payments: list[PaymentRecord]
    bank_lines: list[BankRecord]
    events: list[CaseEvent]


class Decision(BaseModel):
    decision: Literal["approve", "reject", "resolve"]
    reviewer: Annotated[str, required_text(max_length=100)]
    note: Annotated[str, required_text(max_length=2000)]


class Candidate(BaseModel):
    case_id: int
    record_id: str
    reference: str
    amount_cents: int
    date: date


class Link(BaseModel):
    case_ids: Annotated[list[int], Field(min_length=1, max_length=20)]
    reviewer: Annotated[str, required_text(max_length=100)]
    note: Annotated[str, required_text(max_length=2000)]


class ResultCount(BaseModel):
    side: Literal["company", "bank"]
    result: Literal["automatic", "reviewed", "duplicate", "money_out", "closed", "waiting"]
    records: int
    amount_cents: int


class OpenCases(BaseModel):
    type: str
    cases: int
    amount_cents: int
    oldest: date


class SpotChecks(BaseModel):
    checked: int
    wrong: int
    waiting: int


class Summary(BaseModel):
    results: list[ResultCount]
    open_cases: list[OpenCases]
    spot_checks: SpotChecks


# --- The calls ---


@contextmanager
def case_errors():
    """Turn problems with a case into the matching web error."""
    try:
        yield
    except CaseNotFound as error:
        raise HTTPException(404, str(error)) from None
    except CaseAlreadyClosed as error:
        raise HTTPException(409, str(error)) from None
    except DecisionNotAllowed as error:
        raise HTTPException(422, str(error)) from None


class Settings(BaseModel):
    """What the pages need to know about how this copy of the app is set up."""

    demo: bool
    reviewer: str | None  # fixed in the demo, otherwise typed by the person
    notes: dict[str, list[str]]  # the notes to choose from, for each decision


def check_demo_rules(decision: str, reviewer: str, note: str) -> None:
    problem = demo.find_problem(decision, reviewer, note)
    if problem is not None:
        raise HTTPException(422, problem)


@app.get("/settings")
def read_settings() -> Settings:
    if demo.is_on():
        return Settings(demo=True, reviewer=demo.REVIEWER, notes=demo.NOTES)
    return Settings(demo=False, reviewer=None, notes={})


@app.get("/health")
def read_health(database: Database) -> dict[str, str]:
    """Answers only if the database does too."""
    with database.connect() as connection:
        connection.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.post("/imports", status_code=201, responses={422: {"model": ImportSummary}})
def add_import(
    database: Database,
    response: Response,
    kind: Annotated[Literal["company", "bank"], Form()],
    file: UploadFile,
) -> ImportSummary:
    """Check a CSV or Excel file and save it if every row is good."""
    content = file.file.read(MAX_FILE_BYTES + 1)
    if len(content) > MAX_FILE_BYTES:
        raise HTTPException(413, "The file is larger than 10 MB.")
    result = import_file(database, file.filename or "", content, kind)
    if result.status == "refused":
        response.status_code = 422
    return ImportSummary(
        import_id=result.import_id,
        status=result.status,
        row_count=result.row_count,
        errors=[ImportProblem(**vars(error)) for error in result.errors],
    )


@app.get("/imports/{import_id}/errors")
def read_import_errors(database: Database, import_id: Id) -> list[ImportProblem]:
    with database.connect() as connection:
        found = connection.execute(
            text("SELECT 1 FROM imports WHERE id = :id"), {"id": import_id}
        ).scalar()
        if found is None:
            raise HTTPException(404, f"There is no import {import_id}.")
        rows = connection.execute(
            text("""
                SELECT row_number, column_name AS "column", problem
                FROM import_errors
                WHERE import_id = :id
                ORDER BY id
            """),
            {"id": import_id},
        ).mappings()
        return [ImportProblem(**row) for row in rows]


@app.post("/runs", status_code=201)
def add_run(database: Database) -> RunSummary:
    """Run the matching rules on every record that is still waiting."""
    try:
        return RunSummary(**run_matching(database))
    except NothingToMatch as error:
        raise HTTPException(409, str(error)) from None


@app.get("/cases")
def read_cases(
    database: Database,
    status: Literal["open", "closed"] | None = "open",
    type: str | None = None,
    min_amount_cents: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
    before: date | None = None,
    after: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
) -> CasePage:
    """The review queue, oldest first. `after` skips everything up to that case."""
    return CasePage(
        **list_cases(
            database,
            status=status,
            case_type=type,
            min_amount_cents=min_amount_cents,
            before=before,
            after=after,
            limit=limit,
            offset=offset,
        )
    )


@app.get("/cases/{case_id}")
def read_case(database: Database, case_id: Id) -> CaseDetail:
    """One case: the records on both sides, the reason and the history."""
    with case_errors():
        return CaseDetail(**get_case(database, case_id))


@app.post("/cases/{case_id}/decision")
def add_decision(database: Database, case_id: Id, body: Decision) -> CaseDetail:
    """Close a case. The note is required, and the decision can't be changed later."""
    check_demo_rules(body.decision, body.reviewer, body.note)
    with case_errors():
        decide_case(database, case_id, body.decision, body.reviewer, body.note)
    return CaseDetail(**get_case(database, case_id))


@app.get("/cases/{case_id}/candidates")
def read_candidates(database: Database, case_id: Id) -> list[Candidate]:
    """Waiting records from the other side that might belong with this one."""
    with case_errors():
        return [Candidate(**row) for row in find_candidates(database, case_id)]


@app.post("/cases/{case_id}/link")
def add_link(database: Database, case_id: Id, body: Link) -> CaseDetail:
    """Join this record with records from other cases, and close all of them."""
    check_demo_rules("link", body.reviewer, body.note)
    with case_errors():
        link_cases(database, case_id, body.case_ids, body.reviewer, body.note)
    return CaseDetail(**get_case(database, case_id))


@app.get("/reports/summary")
def read_summary(database: Database) -> Summary:
    """How much is matched, what is still open, and what the spot checks found."""
    return Summary(**get_summary(database))


@app.get("/reports/export")
def read_export(database: Database) -> Response:
    """The same results as an Excel file, with every record."""
    return Response(
        make_export(database),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="payment-desk-{date.today()}.xlsx"'},
    )
