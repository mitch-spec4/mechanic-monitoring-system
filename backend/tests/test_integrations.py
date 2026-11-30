"""Calendar feeds, API keys, the public API (v1) and webhooks (Business plan)."""
import hashlib
import hmac
import json
from datetime import date, timedelta

import pytest

from app import db
from app.models import AuditEvent, Job, Subscription, User
from app.models.integrations import ApiKey, WebhookDelivery, WebhookEndpoint
from app.services import integrations
from app.utils.time import utcnow


def boss(auth):
    return auth("boss@acme.test")


@pytest.fixture
def business(app, data):
    db.session.add(Subscription(company_id=data["acme"], plan="business", interval="month", status="active"))
    db.session.commit()
    app.config.update(WEBHOOKS_ALLOW_PRIVATE=True)


def make_key(client, auth, scopes=("jobs:read", "jobs:write", "equipment:read", "customers:read", "requests:read")):
    response = client.post("/api/integrations/keys", headers=boss(auth), json={"name": "ERP sync", "scopes": list(scopes)})
    assert response.status_code == 201, response.get_json()
    return response.get_json()["key"]


def bearer(key):
    return {"Authorization": f"Bearer {key}"}


# ---------- API keys and the public API ----------


def test_keys_are_shown_once_and_stored_hashed(client, auth, data, business):
    key = make_key(client, auth)
    assert key.startswith("mp_")
    stored = ApiKey.query.one()
    assert stored.key_hash == hashlib.sha256(key.encode()).hexdigest() and key not in str(stored.__dict__)
    listed = client.get("/api/integrations", headers=boss(auth)).get_json()["keys"][0]
    assert "key" not in listed and listed["prefix"] == stored.prefix
    assert AuditEvent.query.filter_by(action="api_key_created").count() == 1


def test_the_api_reads_the_companys_records_only(client, auth, data, business):
    key = make_key(client, auth)
    jobs = client.get("/api/v1/jobs", headers=bearer(key)).get_json()
    assert [job["id"] for job in jobs["jobs"]] == [data["job"]] and jobs["total"] == 1
    assert client.get(f"/api/v1/jobs/{data['job']}", headers=bearer(key)).get_json()["job"]["title"] == "Fix generator"
    assert client.get(f"/api/v1/equipment/{data['other_machine']}", headers=bearer(key)).status_code == 404
    assert client.get("/api/v1/customers", headers=bearer(key)).get_json()["customers"][0]["name"] == "Acme Customer"
    assert client.get("/api/v1/requests", headers=bearer(key)).get_json()["requests"] == []
    assert client.get("/api/v1").get_json()["version"] == "v1"


def test_scopes_and_bad_keys(client, auth, data, business):
    read_only = make_key(client, auth, scopes=["jobs:read"])
    assert client.post("/api/v1/jobs", headers=bearer(read_only), json={"title": "x", "description": "y"}).status_code == 403
    assert client.get("/api/v1/customers", headers=bearer(read_only)).status_code == 403
    assert client.get("/api/v1/jobs", headers=bearer("mp_nothing_here")).status_code == 401
    assert client.get("/api/v1/jobs").status_code == 401
    # A signed-in session isn't an API key.
    assert client.get("/api/v1/jobs", headers=boss(auth)).status_code == 401
    assert client.post("/api/integrations/keys", headers=boss(auth), json={"name": "x", "scopes": ["root"]}).status_code == 400


def test_revoked_keys_stop_working(client, auth, data, business):
    key = make_key(client, auth)
    stored = ApiKey.query.one()
    client.post(f"/api/integrations/keys/{stored.id}/revoke", headers=boss(auth))
    assert client.get("/api/v1/jobs", headers=bearer(key)).status_code == 401


def test_creating_and_changing_jobs_through_the_api(client, auth, data, business):
    key = make_key(client, auth)
    created = client.post(
        "/api/v1/jobs",
        headers=bearer(key),
        json={"title": "From the ERP", "description": "Quarterly check", "equipment_id": data["machine"], "technician_id": data["mechanic"], "due_date": "2027-02-01"},
    )
    assert created.status_code == 201, created.get_json()
    job = created.get_json()["job"]
    assert job["status"] == "Assigned" and job["customer_id"] == data["acme_customer"]
    assert client.post("/api/v1/jobs", headers=bearer(key), json={"title": "x", "description": "y", "equipment_id": data["other_machine"]}).status_code == 404
    changed = client.patch(f"/api/v1/jobs/{job['id']}", headers=bearer(key), json={"priority": "Urgent", "status": "Completed"})
    assert changed.get_json()["job"]["priority"] == "Urgent" and changed.get_json()["job"]["status"] == "Assigned"
    assert {e.action for e in AuditEvent.query.all()} >= {"api_job_created", "api_job_updated"}


def test_the_api_is_rate_limited(app, client, auth, data, business):
    key = make_key(client, auth, scopes=["jobs:read"])
    app.config.update(RATELIMIT_ENABLED=True, API_RATE_LIMIT="3 per minute")
    assert [client.get("/api/v1/jobs", headers=bearer(key)).status_code for _ in range(4)] == [200, 200, 200, 429]


def test_business_plan_only(client, auth, data):
    db.session.add(Subscription(company_id=data["acme"], plan="professional", interval="month", status="active"))
    db.session.commit()
    assert client.get("/api/integrations", headers=boss(auth)).status_code == 403


# ---------- Calendar ----------


def test_a_technician_subscribes_to_their_calendar(client, auth, data, business):
    job = db.session.get(Job, data["job"])
    job.due_date = date(2027, 3, 4)
    job.description = "Overheats; check fan, belt"
    db.session.add(
        Job(title="Booked visit", description="x", company_id=data["acme"], mechanic_id=data["mechanic"], status="Assigned",
            scheduled_start=utcnow().replace(microsecond=0) + timedelta(days=1), scheduled_end=utcnow().replace(microsecond=0) + timedelta(days=1, hours=2))
    )
    db.session.commit()
    response = client.post("/api/integrations/calendar", headers=auth("mech@acme.test"))
    assert response.status_code == 200
    url = response.get_json()["url"]
    token = url.rsplit("/", 1)[1].removesuffix(".ics")
    assert db.session.get(User, data["mechanic"]).calendar_token_hash == hashlib.sha256(token.encode()).hexdigest()
    feed = client.get(f"/api/calendar/{token}.ics")
    assert feed.status_code == 200 and feed.mimetype == "text/calendar"
    body = feed.get_data(as_text=True)
    assert body.startswith("BEGIN:VCALENDAR\r\n") and body.count("BEGIN:VEVENT") == 2
    assert "DTSTART;VALUE=DATE:20270304" in body and "DESCRIPTION:Overheats\\; check fan\\, belt" in body
    assert all(len(line.encode()) <= 75 for line in body.split("\r\n"))
    # A new link ends the old one.
    client.post("/api/integrations/calendar", headers=auth("mech@acme.test"))
    assert client.get(f"/api/calendar/{token}.ics").status_code == 404
    assert client.get("/api/calendar/guess.ics").status_code == 404
    assert client.post("/api/integrations/calendar", headers=boss(auth)).status_code == 403


def test_long_lines_fold_without_splitting_characters():
    line = "SUMMARY:" + "Kifaa cha jenereta—kazi ya matengenezo " * 5
    folded = integrations.fold(line)
    assert all(len(part.encode()) <= 75 for part in folded.split("\r\n"))
    assert folded.replace("\r\n ", "") == line


# ---------- Webhooks ----------


def add_webhook(client, auth, events=("job.created", "job.completed")):
    response = client.post("/api/integrations/webhooks", headers=boss(auth), json={"url": "https://hooks.example.com/mp", "events": list(events)})
    assert response.status_code == 201, response.get_json()
    return response.get_json()["secret"]


class Captured:
    def __init__(self, monkeypatch, status=200):
        self.calls = []
        self.status = status

        def fake(request, timeout):
            self.calls.append(request)
            if self.status >= 400:
                raise integrations.urllib.error.HTTPError(request.full_url, self.status, "Bad", {}, None)

            class Answer:
                status = self.status

                def __enter__(inner):
                    return inner

                def __exit__(inner, *args):
                    return False

            return Answer()

        monkeypatch.setattr(integrations.urllib.request, "urlopen", fake)


def test_events_are_signed_and_delivered(app, client, auth, data, business, monkeypatch):
    app.config["WEBHOOKS_INLINE"] = True
    secret = add_webhook(client, auth)
    sent = Captured(monkeypatch)
    client.post("/api/jobs", headers=boss(auth), json={"title": "Hooked", "description": "x"})
    [request] = sent.calls
    body = request.data
    assert json.loads(body)["event"] == "job.created" and json.loads(body)["data"]["title"] == "Hooked"
    headers = {k.lower(): v for k, v in request.header_items()}
    expected = "sha256=" + hmac.new(secret.encode(), headers["x-mechanicpro-timestamp"].encode() + b"." + body, hashlib.sha256).hexdigest()
    assert headers["x-mechanicpro-signature"] == expected
    assert WebhookDelivery.query.one().status == "delivered"


def test_failed_deliveries_retry_then_give_up(app, client, auth, data, business, monkeypatch):
    app.config["WEBHOOKS_INLINE"] = True
    add_webhook(client, auth)
    Captured(monkeypatch, status=500)
    client.post("/api/jobs", headers=boss(auth), json={"title": "Hooked", "description": "x"})
    delivery = WebhookDelivery.query.one()
    assert delivery.status == "pending" and delivery.attempts == 1 and delivery.last_status_code == 500
    later = utcnow()
    for _ in range(10):
        later += timedelta(hours=13)
        integrations.deliver_due(now=later)
    assert delivery.status == "failed" and delivery.attempts == 6


def test_only_subscribed_events_are_sent(app, client, auth, data, business, monkeypatch):
    app.config["WEBHOOKS_INLINE"] = True
    add_webhook(client, auth, events=["job.completed"])
    sent = Captured(monkeypatch)
    client.post("/api/jobs", headers=boss(auth), json={"title": "Quiet", "description": "x"})
    assert sent.calls == [] and WebhookDelivery.query.count() == 0


def test_webhook_addresses_are_checked(app, client, auth, data, business):
    app.config.update(WEBHOOKS_ALLOW_PRIVATE=False)
    for url in ("http://hooks.example.com/x", "https://127.0.0.1/x", "https://localhost/x", "https://10.0.0.5/x", "https://169.254.169.254/latest"):
        response = client.post("/api/integrations/webhooks", headers=boss(auth), json={"url": url, "events": ["job.created"]})
        assert response.status_code == 400, url
    assert client.post("/api/integrations/webhooks", headers=boss(auth), json={"url": "https://8.8.8.8/x", "events": ["nope"]}).status_code == 400


def test_secrets_stay_out_of_the_data_export(client, auth, data, business):
    from app.services.data_export import SECRET_COLUMNS

    add_webhook(client, auth)
    make_key(client, auth)
    assert {"secret", "key_hash", "calendar_token_hash"} <= SECRET_COLUMNS
    assert WebhookEndpoint.query.count() == 1
