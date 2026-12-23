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
        "SUPPORT_EMAIL": "support@mechanicpro.test",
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


app = create_app()
with app.app_context():
    # Two more companies for the platform owners' page: the owners' own, and one to suspend.
    from app import db  # noqa: E402
    from app.models import Company, User  # noqa: E402
    from app.services import two_factor  # noqa: E402
    from app.services.legal import record_agreement  # noqa: E402
    from app.utils.time import utcnow  # noqa: E402

    for company_name, name, email, owner in (("Platform Owners", "Olivia Owner", "owner@mechanicpro.test", True), ("Spare Engineering", "Sam Spare", "spare@mechanicpro.test", False)):
        company = Company(name=company_name, location="Nairobi")
        db.session.add(company)
        db.session.flush()
        person = User(name=name, email=email, role="boss", company_id=company.id, email_verified_at=utcnow(), is_platform_admin=owner)
        person.set_password("password")
        person.totp_secret = two_factor.encrypt_secret("MECHANICPRODEMO2")
        person.totp_enabled_at = utcnow()
        record_agreement(person)
        db.session.add(person)
    db.session.commit()

app.run(host="127.0.0.1", port=int(os.getenv("E2E_API_PORT", "5000")))
