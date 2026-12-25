"""Checks on the web API: the whole path a reviewer takes, and bad requests."""

import pytest
from fastapi.testclient import TestClient

from app.api import MAX_FILE_BYTES, app, get_engine

COMPANY = (
    b"payment_id,reference,customer_id,amount,date\n"
    b"P1,INV-1,C1,100.00,2026-09-01\n"  # the bank took $2.50
    b"P2,INV-2,C2,900.00,2026-09-05\n"  # never reached the bank
)
BANK = b"bank_id,reference,amount,date,description\nB1,INV-1,97.50,2026-09-01,WIRE\n"


@pytest.fixture
def client(engine):
    app.dependency_overrides[get_engine] = lambda: engine
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def queue(client):
    """The two cases left after importing both files and running the rules."""
    assert upload(client, "company", COMPANY).status_code == 201
    assert upload(client, "bank", BANK).status_code == 201
    assert client.post("/runs").status_code == 201
    return client.get("/cases").json()["cases"]


def upload(client, kind, content, name="file.csv"):
    return client.post("/imports", data={"kind": kind}, files={"file": (name, content)})


def decide(client, case_id, **changes):
    body = {"decision": "approve", "reviewer": "Amy", "note": "Checked.", **changes}
    return client.post(f"/cases/{case_id}/decision", json=body)


def test_from_import_to_closed_case(client, queue):
    assert [(c["type"], c["amount_cents"]) for c in queue] == [
        ("bank_fee", 10000),
        ("unmatched_payment", 90000),
    ]
    case = client.get(f"/cases/{queue[0]['id']}").json()
    assert case["payments"][0]["payment_id"] == "P1"
    assert case["bank_lines"][0]["bank_id"] == "B1"
    assert "$2.50" in case["reason"]

    answer = decide(client, case["id"], note="  The bank confirmed the fee.  ")
    assert answer.status_code == 200
    assert answer.json()["status"] == "closed"
    assert answer.json()["events"][-1]["note"] == "The bank confirmed the fee."
    assert client.get("/cases").json()["total"] == 1
    assert client.get("/cases", params={"status": "closed"}).json()["total"] == 1


def test_queue_filters_and_pages(client, queue):
    def ids(**params):
        page = client.get("/cases", params=params).json()
        return page["total"], [c["id"] for c in page["cases"]]

    fee, missing = (c["id"] for c in queue)
    assert ids(type="bank_fee") == (1, [fee])
    assert ids(min_amount_cents=10001) == (1, [missing])
    assert ids(before="2026-09-04") == (1, [fee])
    assert ids(limit=1) == (2, [fee])
    assert ids(limit=1, offset=1) == (2, [missing])
    assert ids(offset=5) == (2, [])


def test_bad_file_is_refused_with_its_problems(client):
    answer = upload(client, "company", COMPANY.replace(b"900.00", b"9OO.00"))
    assert answer.status_code == 422
    body = answer.json()
    assert body["status"] == "refused"
    assert [(e["row_number"], e["column"]) for e in body["errors"]] == [(3, "amount")]
    assert client.get(f"/imports/{body['import_id']}/errors").json() == body["errors"]


def test_large_file_is_refused(client):
    assert upload(client, "company", b"x" * (MAX_FILE_BYTES + 1)).status_code == 413


def test_run_without_files(client):
    answer = client.post("/runs")
    assert answer.status_code == 409
    assert "Import" in answer.json()["detail"]


@pytest.mark.parametrize(
    "changes",
    [
        {"note": ""},
        {"note": "   "},
        {"note": "a\x00b"},
        {"reviewer": " "},
        {"decision": "delete"},
        {"decision": "resolve"},  # only for a record without a match
    ],
)
def test_bad_decisions_change_nothing(client, queue, changes):
    case_id = queue[0]["id"]
    assert decide(client, case_id, **changes).status_code == 422
    assert client.get(f"/cases/{case_id}").json()["status"] == "open"


def test_case_cannot_be_decided_twice(client, queue):
    assert decide(client, queue[0]["id"]).status_code == 200
    assert decide(client, queue[0]["id"], decision="reject").status_code == 409


def test_link_through_the_api(client, queue):
    upload(client, "bank", BANK.replace(b"B1,INV-1,97.50", b"B2,,900.00"))
    client.post("/runs")
    case_id = queue[1]["id"]
    [candidate] = client.get(f"/cases/{case_id}/candidates").json()
    assert candidate["record_id"] == "B2"

    body = {"case_ids": [candidate["case_id"]], "reviewer": "Amy", "note": "Same amount."}
    empty = client.post(f"/cases/{case_id}/link", json={**body, "case_ids": []})
    assert empty.status_code == 422
    assert client.post(f"/cases/{case_id}/link", json=body).json()["status"] == "closed"
    assert client.post(f"/cases/{case_id}/link", json=body).status_code == 409


@pytest.mark.parametrize("path", ["/cases/999", "/cases/999/candidates", "/imports/999/errors"])
def test_unknown_ids(client, path):
    assert client.get(path).status_code == 404
