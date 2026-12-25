"""Run the API on the emptied test database, for the browser test in frontend/e2e.

Don't run it at the same time as pytest: both empty the same database.
"""

import sys
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from empty_database import connect_to_empty_test_database  # noqa: E402

from app.api import app, get_engine  # noqa: E402  (needs the line above)

if __name__ == "__main__":
    engine = connect_to_empty_test_database()
    app.dependency_overrides[get_engine] = lambda: engine
    uvicorn.run(app, port=8123, log_level="warning")
