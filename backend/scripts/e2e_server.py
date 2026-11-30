"""Start the API on a fresh, seeded throwaway database for the browser tests.

Usage (from backend/): python scripts/e2e_server.py
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
DB_PATH = Path(tempfile.gettempdir()) / "mechanicpro-e2e.db"

os.environ.update(
    {
        "APP_ENV": "development",
        "DATABASE_URL": f"sqlite:///{DB_PATH.as_posix()}",
        "LOGIN_RATE_LIMIT": "1000 per minute",
        "EMAIL_RATE_LIMIT": "1000 per minute",
        "DEMO_RATE_LIMIT": "1000 per minute",
        # Emails go to the log; the tests read them back from /api/test/outbox to open their links.
        "EMAIL_BACKEND": "log",
        "TEST_OUTBOX": "1",
    }
)
DB_PATH.unlink(missing_ok=True)
subprocess.run([sys.executable, "seed.py"], cwd=BACKEND, check=True)

sys.path.insert(0, str(BACKEND))
import sqlite3  # noqa: E402

from sqlalchemy import event  # noqa: E402
from sqlalchemy.engine import Engine  # noqa: E402

from app import create_app  # noqa: E402


@event.listens_for(Engine, "connect")
def _no_disk_flushes(dbapi_connection, _record):
    # This database is thrown away: skip the flush to disk on every commit (slow on Windows runners).
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA synchronous=OFF")
        cursor.execute("PRAGMA journal_mode=MEMORY")
        cursor.close()


create_app().run(host="127.0.0.1", port=int(os.getenv("E2E_API_PORT", "5000")))
