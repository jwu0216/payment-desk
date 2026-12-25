"""Check a running demo from the outside, the way a visitor reaches it.

    python scripts/check_demo.py ADDRESS RESET COMMAND ...

For the Docker demo on this computer:

    python scripts/check_demo.py http://localhost:8080 docker compose exec -T nightly \
        python backend/demo_data.py now

It approves one case and resets the demo, so everything visitors did is erased.
"""

import json
import subprocess
import sys
import time
import urllib.error
import urllib.request


def ask(address: str, body: dict | None = None):
    """Send a request. Return the status and the answer."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(address, data, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as answer:
            status, content = answer.status, answer.read()
    except urllib.error.HTTPError as error:
        status, content = error.code, error.read()
    try:
        return status, json.loads(content)
    except ValueError:
        return status, content.decode()


def wait_until_ready(address: str) -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            if ask(address + "/api/health")[0] == 200:
                return
        except OSError:
            pass
        time.sleep(1)
    sys.exit("The demo did not start within a minute.")


def expect(what: str, good: bool) -> None:
    print("ok  " if good else "FAIL", what)
    if not good:
        sys.exit(1)


def check(address: str, reset_command: list[str]) -> None:
    def reviewed() -> int:
        results = ask(address + "/api/reports/summary")[1]["results"]
        return sum(row["records"] for row in results if row["result"] == "reviewed")

    wait_until_ready(address)
    expect("a page opens at its own address", 'id="root"' in ask(address + "/cases/1")[1])
    settings = ask(address + "/api/settings")[1]
    expect("demo mode is on", settings["demo"])
    expect(
        "an upload sent straight to the API is refused", ask(address + "/api/imports", {})[0] == 403
    )

    case = ask(address + "/api/cases?type=bank_fee")[1]["cases"][0]["id"]
    decision_address = f"{address}/api/cases/{case}/decision"
    decision = {"decision": "approve", "reviewer": settings["reviewer"], "note": "My own text"}
    expect("a visitor's own text is refused", ask(decision_address, decision)[0] == 422)

    before = reviewed()
    decision["note"] = settings["notes"]["approve"][0]
    expect("a decision is accepted", ask(decision_address, decision)[0] == 200)
    expect("the decision shows in the results", reviewed() == before + 2)
    subprocess.run(reset_command, check=True)
    expect("the reset removes it", reviewed() == 0)
    expect("the case is open again", ask(f"{address}/api/cases/{case}")[1]["status"] == "open")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    check(sys.argv[1].rstrip("/"), sys.argv[2:])
