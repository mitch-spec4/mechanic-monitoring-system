"""Calendar feeds, API keys, the public API (v1) and webhooks (Business plan)."""
import hashlib
import hmac
import json
import socket
from datetime import date, timedelta

import pytest

from app import db
from app.models import AuditEvent, Job, Subscription, User
from app.models.integrations import ApiKey, WebhookDelivery, WebhookEndpoint
from app.services import integrations
from app.utils.time import utcnow
from app.utils.validation import ValidationError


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
    """Stands in for the network: records each POST and answers with a status code."""

    def __init__(self, monkeypatch, status=200):
        self.calls = []
        self.status = status

        def fake(url, body, headers):
            self.calls.append({"url": url, "body": body, "headers": {k.lower(): v for k, v in headers.items()}})
            return self.status

        monkeypatch.setattr(integrations, "post", fake)


def test_events_are_signed_and_delivered(app, client, auth, data, business, monkeypatch):
    app.config["WEBHOOKS_INLINE"] = True
    secret = add_webhook(client, auth)
    sent = Captured(monkeypatch)
    client.post("/api/jobs", headers=boss(auth), json={"title": "Hooked", "description": "x"})
    [call] = sent.calls
    body, headers = call["body"], call["headers"]
    assert call["url"] == "https://hooks.example.com/mp"
    assert json.loads(body)["event"] == "job.created" and json.loads(body)["data"]["title"] == "Hooked"
    expected = "sha256=" + hmac.new(secret.encode(), headers["x-mechanicpro-timestamp"].encode() + b"." + body, hashlib.sha256).hexdigest()
    assert headers["x-mechanicpro-signature"] == expected
    assert WebhookDelivery.query.one().status == "delivered"


def test_new_deliveries_go_once_the_response_has_been_sent(app, client, auth, data, business, monkeypatch):
    app.config["WEBHOOKS_AFTER_RESPONSE"] = True
    add_webhook(client, auth)
    sent = Captured(monkeypatch)
    for title in ("First", "Second"):
        # buffered: the test client closes the response, as a server does once it's sent.
        response = client.post("/api/jobs", headers=boss(auth), json={"title": title, "description": "x"}, buffered=True)
        assert response.status_code == 201
    assert [json.loads(call["body"])["data"]["title"] for call in sent.calls] == ["First", "Second"]
    assert {delivery.status for delivery in WebhookDelivery.query.all()} == {"delivered"}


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
    refused = (
        "http://hooks.example.com/x",
        "https://127.0.0.1/x",
        "https://localhost/x",
        "https://10.0.0.5/x",
        "https://169.254.169.254/latest",
        "https://[::1]/x",
        "https://[::ffff:127.0.0.1]/x",
        "https://100.64.0.1/x",
        "https://224.0.0.1/x",
        "https://hooks.example.com:99999/x",
    )
    for url in refused:
        response = client.post("/api/integrations/webhooks", headers=boss(auth), json={"url": url, "events": ["job.created"]})
        assert response.status_code == 400, url
    assert client.post("/api/integrations/webhooks", headers=boss(auth), json={"url": "https://8.8.8.8/x", "events": ["nope"]}).status_code == 400


def test_the_address_checked_is_the_one_connected_to(app, monkeypatch):
    """No second DNS lookup between the check and the connection (one answering 127.0.0.1 the second
    time would get past the check), and every send looks again."""
    app.config.update(WEBHOOKS_ALLOW_PRIVATE=False)
    answers = iter(["93.184.216.34", "127.0.0.1"])
    lookups, connected = [], []

    def lookup(host, port, *args, **kwargs):
        lookups.append(host)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (next(answers), port))]

    class Refusing:
        def __init__(self, *args):
            pass

        def settimeout(self, seconds):
            pass

        def connect(self, address):
            connected.append(address)
            raise ConnectionRefusedError("refused")

        def close(self):
            pass

    with monkeypatch.context() as patch:
        patch.setattr(integrations.socket, "getaddrinfo", lookup)
        patch.setattr(integrations.socket, "socket", Refusing)
        with pytest.raises(ConnectionRefusedError):
            integrations.post("https://hooks.example.com/in", b"{}", {})
        with pytest.raises(ValidationError):
            integrations.post("https://hooks.example.com/in", b"{}", {})
    assert connected == [("93.184.216.34", 443)] and lookups == ["hooks.example.com"] * 2


def test_redirects_are_not_followed(app, client, auth, data, business, monkeypatch):
    """A redirect could point anywhere, the server's own network too: the answer counts as it is."""
    opened = []

    class Redirecting:
        def __init__(self, host, port, **kwargs):
            opened.append((host, port))

        def request(self, method, target, body=None, headers=None):
            opened.append((method, target))

        def getresponse(self):
            return type("Answer", (), {"status": 302})()

        def close(self):
            pass

    with monkeypatch.context() as patch:
        patch.setattr(integrations.http.client, "HTTPSConnection", Redirecting)
        assert integrations.post("https://hooks.example.com:8443/in?team=north side", b"{}", {}) == 302
    assert opened == [("hooks.example.com", 8443), ("POST", "/in?team=north%20side")]

    app.config["WEBHOOKS_INLINE"] = True
    add_webhook(client, auth)
    Captured(monkeypatch, status=302)
    client.post("/api/jobs", headers=boss(auth), json={"title": "Hooked", "description": "x"})
    delivery = WebhookDelivery.query.one()
    assert delivery.status == "pending" and delivery.last_status_code == 302 and delivery.last_error == "HTTP 302"


def test_a_run_tries_a_failing_endpoint_once_and_keeps_to_its_time(app, client, auth, data, business, monkeypatch):
    add_webhook(client, auth)
    for title in ("One", "Two", "Three"):
        client.post("/api/jobs", headers=boss(auth), json={"title": title, "description": "x"})
    assert WebhookDelivery.query.count() == 3
    sent = Captured(monkeypatch, status=503)
    assert integrations.deliver_due(now=utcnow() + timedelta(seconds=1)) == {"webhook_deliveries": 1, "delivered": 0}
    # Answering again: a run out of time starts no new try, and the next run sends the rest.
    sent.status = 200
    later = utcnow() + timedelta(minutes=2)
    app.config["WEBHOOKS_TIME_BUDGET"] = 0
    assert integrations.deliver_due(now=later) == {"webhook_deliveries": 1, "delivered": 1}
    app.config["WEBHOOKS_TIME_BUDGET"] = 50
    assert integrations.deliver_due(now=later) == {"webhook_deliveries": 2, "delivered": 2}
    assert len(sent.calls) == 4

    # A switched-off webhook's deliveries wait for it.
    client.post("/api/jobs", headers=boss(auth), json={"title": "Four", "description": "x"})
    endpoint = WebhookEndpoint.query.one()
    client.patch(f"/api/integrations/webhooks/{endpoint.id}", headers=boss(auth), json={"active": False})
    assert integrations.deliver_due(now=later + timedelta(minutes=5))["webhook_deliveries"] == 0


def test_secrets_stay_out_of_the_data_export(client, auth, data, business):
    from app.services.data_export import SECRET_COLUMNS

    add_webhook(client, auth)
    make_key(client, auth)
    assert {"secret", "key_hash", "calendar_token_hash"} <= SECRET_COLUMNS
    assert WebhookEndpoint.query.count() == 1
