"""Demo mode: rules for a copy of the app that strangers can open.

It is off unless the setting DEMO_MODE is "on". Hiding a button isn't enough,
because anyone can send a request without using the pages. So every rule here is
checked by the API.
"""

import os
import time
from collections import Counter

from starlette.responses import JSONResponse

# Visitors can't type a name or a note, so they can't leave text for others.
REVIEWER = "Demo visitor"
NOTES = {
    "approve": [
        "The records describe the same payment.",
        "The bank explained the difference.",
        "The customer confirmed the payment.",
    ],
    "reject": [
        "The records belong to different payments.",
        "The customer says these are separate payments.",
    ],
    "link": [
        "The amounts and dates fit together.",
        "The customer confirmed the payment.",
    ],
    "resolve": [
        "There is no matching record on the other side.",
        "The company will contact the customer.",
        "The bank is looking into it.",
    ],
}

REQUESTS_PER_MINUTE = 120  # opening a case takes about 3
MAX_BODY_BYTES = 10_000  # a decision is far smaller
CLOSED_PATHS = ("/imports", "/runs")


def is_on() -> bool:
    value = os.environ.get("DEMO_MODE", "off")
    if value not in ("on", "off"):
        # Guessing here could leave uploads open on a public site.
        raise RuntimeError(f'DEMO_MODE must be "on" or "off", not "{value}".')
    return value == "on"


def find_problem(decision: str, reviewer: str, note: str) -> str | None:
    """Say why the demo can't accept a decision, or return None if it can."""
    if not is_on():
        return None
    if reviewer != REVIEWER:
        return f"In the demo, the reviewer is always {REVIEWER}."
    if note not in NOTES[decision]:
        return "In the demo, choose a note from the list that goes with this decision."
    return None


class DemoGuard:
    """Stops requests that the demo doesn't allow, before their body is read.

    A route in FastAPI runs only after the whole upload has arrived. That is too
    late on a small server, so this stands in front of the routes.
    """

    def __init__(self, app, clock=time.time):
        self.app = app
        self.clock = clock
        self.minute = 0
        self.requests = Counter()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and is_on():
            refusal = self.refuse(scope)
            if refusal is not None:
                await refusal(scope, receive, send)
                return
        await self.app(scope, receive, send)

    def refuse(self, scope) -> JSONResponse | None:
        if self.is_over_limit(scope["client"][0] if scope["client"] else ""):
            return _refusal(429, "Too many requests. Wait a minute, then try again.")
        path = scope["path"].removeprefix(scope.get("root_path", ""))
        if scope["method"] != "POST":
            return None
        if path.rstrip("/") in CLOSED_PATHS:
            return _refusal(403, "Importing is turned off in the demo.")
        size = dict(scope["headers"]).get(b"content-length")
        if size is None:
            return _refusal(411, "The request must say how large it is.")
        if int(size) > MAX_BODY_BYTES:
            return _refusal(413, "The request is too large.")
        return None

    def is_over_limit(self, visitor: str) -> bool:
        """Count requests by address. Counts start again every minute."""
        minute = int(self.clock() // 60)
        if minute != self.minute:
            self.minute = minute
            self.requests.clear()  # this also keeps the memory use small
        self.requests[visitor] += 1
        return self.requests[visitor] > REQUESTS_PER_MINUTE


def _refusal(status: int, detail: str) -> JSONResponse:
    headers = {"Retry-After": "60"} if status == 429 else {}
    # The body was never read, so the connection can't be used again.
    return JSONResponse({"detail": detail}, status, {"Connection": "close", **headers})
