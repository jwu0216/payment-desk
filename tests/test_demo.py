"""Checks on the demo: what visitors can't do, and the reset."""

import asyncio
import secrets
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import ProgrammingError

from app import demo
from app.api import app, get_engine
from app.front_door import find_visitor
from app.site import make_site
from demo_data import create_account, restore_sample, seconds_until_reset

VISITOR = "payment_desk_test_visitor"
APPROVE = {
    "decision": "approve",
    "reviewer": demo.REVIEWER,
    "note": demo.NOTES["approve"][0],
}


@pytest.fixture
def demo_on(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "on")


@pytest.fixture
def client(engine):
    """The API with the sample month loaded, on the account that owns the tables."""
    restore_sample(engine)
    app.dependency_overrides[get_engine] = lambda: engine
    yield TestClient(app)
    app.dependency_overrides.clear()


def count(engine, table):
    with engine.connect() as connection:
        return connection.execute(text(f"SELECT count(*) FROM {table}")).scalar()


def first_case(client, kind="bank_fee"):
    return client.get("/cases", params={"type": kind}).json()["cases"][0]["id"]


def test_uploads_and_runs_are_refused_by_the_api(demo_on, engine, client):
    imports = count(engine, "imports")
    file = {"file": ("bank.csv", b"bank_id,reference,amount,date,description\n")}
    for path in ("/imports", "/imports/", "/runs"):
        answer = client.post(path, data={"kind": "bank"}, files=file)
        assert answer.status_code == 403
        assert "turned off" in answer.json()["detail"]
    assert count(engine, "imports") == imports


def test_an_upload_is_refused_before_it_is_read(demo_on):
    async def send_upload():
        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/imports",
            "root_path": "/api",
            "headers": [(b"content-length", b"999999999")],
            "client": ("1.2.3.4", 1),
        }
        sent = []

        async def receive():
            raise AssertionError("The body was read.")

        async def send(message):
            sent.append(message)

        await demo.DemoGuard(app)(scope, receive, send)
        return sent[0]["status"]

    assert asyncio.run(send_upload()) == 403


@pytest.mark.parametrize(
    "changes",
    [
        {"reviewer": "Amy"},
        {"note": "Call me at this number"},
        {"note": demo.NOTES["reject"][0]},  # a listed note, but for another decision
    ],
)
def test_visitors_cannot_leave_their_own_text(demo_on, client, changes):
    case = first_case(client)
    answer = client.post(f"/cases/{case}/decision", json={**APPROVE, **changes})
    assert answer.status_code == 422
    assert client.get(f"/cases/{case}").json()["status"] == "open"


def test_links_follow_the_same_rules(demo_on, client):
    case = first_case(client, "unmatched_payment")
    other = client.get(f"/cases/{case}/candidates").json()[0]["case_id"]
    body = {"case_ids": [other], "reviewer": demo.REVIEWER, "note": "My own text"}
    assert client.post(f"/cases/{case}/link", json=body).status_code == 422
    body["note"] = demo.NOTES["link"][0]
    assert client.post(f"/cases/{case}/link", json=body).status_code == 200


def test_large_requests_are_refused(demo_on, client):
    case = first_case(client)
    body = {**APPROVE, "note": "x" * demo.MAX_BODY_BYTES}
    assert client.post(f"/cases/{case}/decision", json=body).status_code == 413
    chunks = client.post(f"/cases/{case}/decision", content=iter([b"{}"]))
    assert chunks.status_code == 411


def test_a_decision_shows_in_the_results_until_the_reset(demo_on, engine, client):
    def reviewed():
        results = client.get("/reports/summary").json()["results"]
        return sum(r["records"] for r in results if r["result"] == "reviewed")

    assert reviewed() == 0
    case = first_case(client)
    assert client.post(f"/cases/{case}/decision", json=APPROVE).status_code == 200
    assert reviewed() == 2  # one record on each side
    restore_sample(engine)
    assert reviewed() == 0
    assert client.get(f"/cases/{case}").json()["status"] == "open"


def test_a_failed_reset_keeps_the_old_data(engine, client, monkeypatch):
    def fail(_):
        raise RuntimeError("stopped halfway")

    cases = count(engine, "cases")
    monkeypatch.setattr("app.runs.run_matching", fail)
    with pytest.raises(RuntimeError):
        restore_sample(engine)
    assert count(engine, "cases") == cases > 0


def test_each_visitor_has_a_limit_that_starts_again_every_minute(demo_on):
    now = [60.0]
    guard = demo.DemoGuard(app, clock=lambda: now[0])
    answers = [guard.is_over_limit("1.1.1.1") for _ in range(demo.REQUESTS_PER_MINUTE + 1)]
    assert answers == [False] * demo.REQUESTS_PER_MINUTE + [True]
    assert not guard.is_over_limit("2.2.2.2")
    now[0] = 120.0
    assert not guard.is_over_limit("1.1.1.1")


def test_normal_mode_has_none_of_these_limits(client):
    assert client.get("/settings").json() == {"demo": False, "reviewer": None, "notes": {}}
    body = {"decision": "approve", "reviewer": "Amy", "note": "I called the bank."}
    assert client.post(f"/cases/{first_case(client)}/decision", json=body).status_code == 200
    assert client.post("/runs").status_code != 403


def test_a_misspelled_setting_stops_the_app(monkeypatch, tmp_path):
    monkeypatch.setenv("DEMO_MODE", "true")
    with pytest.raises(RuntimeError, match="DEMO_MODE"):
        make_site(tmp_path)


def test_pages_and_api_share_one_address(demo_on, client, tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("the page")
    (tmp_path / "assets" / "a.js").write_text("code")
    site = TestClient(make_site(tmp_path))
    for address in ("/", "/cases/5"):  # the second is handled inside the page
        answer = site.get(address)
        assert (answer.status_code, answer.text) == (200, "the page")
        assert answer.headers["cache-control"] == "no-cache"
    assert "immutable" in site.get("/assets/a.js").headers["cache-control"]
    assert site.get("/assets/old.js").status_code == 404
    assert site.get("/api/health").json() == {"status": "ok"}
    assert site.post("/api/imports", data={"kind": "bank"}).status_code == 403


def test_the_web_account_can_review_but_not_change_the_past(demo_on, engine):
    with engine.connect() as connection:
        allowed = connection.execute(
            text("SELECT rolsuper OR rolcreaterole FROM pg_roles WHERE rolname = current_user")
        ).scalar()
    if not allowed:
        pytest.skip("This database account can't create another one. GitHub runs this test.")

    password = secrets.token_urlsafe(16)
    create_account(engine, VISITOR, password)
    visitor = create_engine(engine.url.set(username=VISITOR, password=password))
    try:
        restore_sample(engine, VISITOR)
        app.dependency_overrides[get_engine] = lambda: visitor
        web = TestClient(app)
        assert web.post(f"/cases/{first_case(web)}/decision", json=APPROVE).status_code == 200
        case = first_case(web, "unmatched_payment")
        other = web.get(f"/cases/{case}/candidates").json()[0]["case_id"]
        body = {"case_ids": [other], "reviewer": demo.REVIEWER, "note": demo.NOTES["link"][0]}
        assert web.post(f"/cases/{case}/link", json=body).status_code == 200
        assert web.get("/reports/export").status_code == 200

        for statement in (
            "DELETE FROM case_events",
            "UPDATE case_events SET note = 'changed'",
            "TRUNCATE case_events CASCADE",
            "UPDATE ledger_payments SET amount_cents = 1",
            "INSERT INTO imports (kind, file_name) VALUES ('bank', 'x')",
            "ALTER TABLE cases ADD COLUMN x TEXT",
            "ALTER TABLE case_events DISABLE TRIGGER ALL",
            "CREATE TABLE mine (x TEXT)",
            "DROP TABLE cases",
        ):
            with pytest.raises(ProgrammingError, match="permission denied|must be owner"):
                with visitor.begin() as connection:
                    connection.execute(text(statement))
    finally:
        app.dependency_overrides.clear()
        visitor.dispose()
        with engine.begin() as connection:
            connection.execute(text(f"DROP OWNED BY {VISITOR}"))
            connection.execute(text(f"DROP ROLE {VISITOR}"))


def test_the_next_reset_is_always_ahead():
    before = datetime(2026, 9, 1, 7, 59, tzinfo=UTC)
    exactly = datetime(2026, 9, 1, 8, 0, tzinfo=UTC)
    assert seconds_until_reset(before) == 60
    assert seconds_until_reset(exactly) == 24 * 60 * 60


def test_only_cloudfront_can_reach_the_public_server(demo_on, client, tmp_path, monkeypatch):
    monkeypatch.setenv("ORIGIN_SECRET", "s3cret")
    (tmp_path / "index.html").write_text("the page")
    site = TestClient(make_site(tmp_path))
    for address in ("/", "/api/settings"):
        assert site.get(address).status_code == 403
        assert site.get(address, headers={"X-Origin-Secret": "wrong"}).status_code == 403
        assert site.get(address, headers={"X-Origin-Secret": "s3cret"}).status_code == 200
    # The health check comes from inside the container, without the secret.
    inside = TestClient(make_site(tmp_path), client=("127.0.0.1", 1))
    assert inside.get("/api/health").status_code == 200


@pytest.mark.parametrize(
    "forwarded, visitor",
    [
        ("1.2.3.4", "1.2.3.4"),
        ("9.9.9.9, 8.8.8.8, 1.2.3.4", "1.2.3.4"),  # the visitor made up the first two
        ("2001:db8:1:2:3:4:5:6", "2001:db8:1:2::/64"),
        ("nonsense", "unknown"),
        ("", "unknown"),
    ],
)
def test_the_visitor_is_the_address_cloudfront_added(forwarded, visitor):
    assert find_visitor([(b"x-forwarded-for", forwarded.encode())]) == visitor


def test_a_made_up_address_does_not_avoid_the_limit(demo_on, client, tmp_path, monkeypatch):
    monkeypatch.setenv("ORIGIN_SECRET", "s3cret")
    monkeypatch.setattr(demo, "REQUESTS_PER_MINUTE", 3)
    monkeypatch.setattr(demo.time, "time", lambda: 10**10)  # a minute no other test uses
    site = TestClient(make_site(tmp_path))

    def ask(forwarded):
        headers = {"X-Origin-Secret": "s3cret", "X-Forwarded-For": forwarded}
        return site.get("/api/settings", headers=headers).status_code

    assert [ask(f"9.9.9.{i}, 1.2.3.4") for i in range(4)] == [200, 200, 200, 429]
    assert ask("5.6.7.8") == 200
