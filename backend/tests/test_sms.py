"""Text messages to customers: the switch, opt-out, numbers, the monthly cap, and the providers.
The log backend is used throughout: nothing is ever sent or paid for in tests."""
import io
import json
from datetime import timedelta

import pytest

from app import db
from app.models import Company, Customer, Job, Subscription
from app.models.sms import SmsMessage
from app.services import sms
from app.utils.time import utcnow


def boss(auth):
    return auth("boss@acme.test")


def mech(auth):
    return auth("mech@acme.test")


@pytest.fixture
def texting(app, data):
    """SMS switched on, a customer with a Kenyan mobile number, and an empty outbox."""
    db.session.get(Company, data["acme"]).sms_enabled = True
    db.session.get(Customer, data["acme_customer"]).phone = "0712 345 678"
    db.session.commit()
    box = app.extensions["sms"].outbox
    box.clear()
    return box


def test_numbers_are_read_the_local_way_or_with_a_country_code():
    assert sms.phone_number("0712 345 678", "KES") == "+254712345678"
    assert sms.phone_number("+255 754 000 111", "KES") == "+255754000111"
    assert sms.phone_number("00256772000111", "KES") == "+256772000111"
    assert sms.phone_number("0712 345 678", "TZS") == "+255712345678"
    for unreadable in ("", None, "call me", "12345", "0712"):
        assert sms.phone_number(unreadable, "KES") is None


def test_on_my_way_texts_the_customer(client, auth, data, texting):
    assert client.post(f"/api/jobs/{data['job']}/on-the-way", headers=mech(auth)).status_code == 200
    assert texting[-1] == {"to": "+254712345678", "body": "Acme Service: Mech One is on the way for Fix generator."}
    assert SmsMessage.query.one().status == "sent"


def test_the_customers_language(client, auth, data, texting):
    from app.models import User

    User.query.filter_by(email="cust@acme.test").one().language = "sw"
    db.session.commit()
    client.post(f"/api/jobs/{data['job']}/on-the-way", headers=mech(auth))
    assert texting[-1]["body"] == "Acme Service: Mech One yuko njiani kwa ajili ya Fix generator."


def test_nothing_goes_while_switched_off(client, auth, data, texting):
    db.session.get(Company, data["acme"]).sms_enabled = False
    db.session.commit()
    client.post(f"/api/jobs/{data['job']}/on-the-way", headers=mech(auth))
    assert len(texting) == 0 and SmsMessage.query.count() == 0


def test_opted_out_and_unreadable_numbers_are_held_back(client, auth, data, texting):
    db.session.get(Customer, data["acme_customer"]).sms_opt_out = True
    db.session.commit()
    sms.text_customer(data["acme_customer"], "on_the_way", "{company}: hi")
    db.session.get(Customer, data["acme_customer"]).sms_opt_out = False
    db.session.get(Customer, data["acme_customer"]).phone = "ring the office"
    sms.text_customer(data["acme_customer"], "on_the_way", "{company}: hi")
    db.session.commit()
    assert [(m.status, m.detail) for m in SmsMessage.query.order_by(SmsMessage.id).all()] == [
        ("skipped", "Opted out"),
        ("skipped", "No phone number that can be texted"),
    ]
    assert len(texting) == 0


def test_the_monthly_cap(client, auth, data, texting):
    db.session.add(Subscription(company_id=data["acme"], plan="professional", interval="month", status="active"))
    db.session.add_all(SmsMessage(company_id=data["acme"], kind="reminder", body="x", status="sent", created_at=utcnow()) for _ in range(200))
    # Last month's don't count.
    db.session.add(SmsMessage(company_id=data["acme"], kind="reminder", body="x", status="sent", created_at=utcnow() - timedelta(days=40)))
    db.session.commit()
    message = sms.text_customer(data["acme_customer"], "on_the_way", "{company}: hi")
    assert (message.status, message.detail) == ("skipped", "Monthly limit reached")
    usage = client.get("/api/sms", headers=boss(auth)).get_json()["sms"]
    assert usage["used"] == 200 and usage["limit"] == 200 and usage["backend"] == "log"


def test_starter_has_no_text_messages(client, auth, data, texting):
    db.session.add(Subscription(company_id=data["acme"], plan="starter", interval="month", status="active"))
    db.session.commit()
    assert sms.text_customer(data["acme_customer"], "on_the_way", "{company}: hi") is None
    assert client.get("/api/sms", headers=boss(auth)).status_code == 403


def test_managers_switch_it_on_and_customers_opt_out(client, auth, data):
    response = client.patch("/api/sms", headers=boss(auth), json={"enabled": True})
    assert response.status_code == 200 and response.get_json()["sms"]["enabled"] is True
    assert client.patch("/api/sms", headers=boss(auth), json={"enabled": "yes"}).status_code == 400
    assert client.patch("/api/sms", headers=mech(auth), json={"enabled": False}).status_code == 403
    assert client.patch("/api/sms/opt-out", headers=auth("cust@acme.test"), json={"opt_out": True}).get_json() == {"opt_out": True}
    assert db.session.get(Customer, data["acme_customer"]).sms_opt_out is True
    assert client.patch(f"/api/customers/{data['acme_customer']}", headers=boss(auth), json={"sms_opt_out": False}).status_code == 200
    assert db.session.get(Customer, data["acme_customer"]).sms_opt_out is False


def test_service_due_texts_the_customer(client, auth, data, texting):
    from datetime import date

    from app.services import equipment

    client.post(
        f"/api/machines/{data['machine']}/plans",
        headers=boss(auth),
        json={"title": "Oil change", "every": 3, "unit": "months", "next_due": (date.today() + timedelta(days=2)).isoformat()},
    )
    equipment.send_due_reminders()
    db.session.commit()
    assert texting[-1]["body"].startswith("Acme Service: Oil change for your Generator is due on")


def test_a_provider_failure_is_logged_not_raised(app, data, texting, monkeypatch):
    def broken(to, body):
        raise RuntimeError("Africa's Talking refused it: InsufficientBalance")

    monkeypatch.setattr(app.extensions["sms"], "send", broken)
    message = sms.text_customer(data["acme_customer"], "on_the_way", "{company}: hi")
    assert message.status == "failed" and "InsufficientBalance" in message.detail


def test_africas_talking_request(app, monkeypatch):
    sent = {}

    class Answer:
        def __init__(self, body):
            self.body = body

        def read(self):
            return self.body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(request, timeout):
        sent.update(url=request.full_url, headers=dict(request.header_items()), data=request.data.decode())
        return Answer(json.dumps({"SMSMessageData": {"Recipients": [{"status": "Success", "messageId": "ATX-1"}]}}).encode())

    monkeypatch.setattr(sms.urllib.request, "urlopen", fake_urlopen)
    sender = sms.AfricasTalkingSender({"SMS_USERNAME": "acme", "SMS_API_KEY": "key-123", "SMS_SENDER": "ACME"})
    assert sender.send("+254712345678", "Hello") == "ATX-1"
    assert sent["url"] == "https://api.africastalking.com/version1/messaging"
    assert sent["headers"]["Apikey"] == "key-123"
    assert "to=%2B254712345678" in sent["data"] and "from=ACME" in sent["data"]


def test_paid_backends_need_their_keys(monkeypatch):
    from app import create_app

    monkeypatch.setenv("SMS_BACKEND", "twilio")
    monkeypatch.delenv("TWILIO_AUTH_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="TWILIO_ACCOUNT_SID"):
        create_app({"SQLALCHEMY_DATABASE_URI": "sqlite://", "TESTING": True})


def test_demo_companies_never_text(client, auth, data, texting):
    db.session.get(Company, data["acme"]).demo_expires_at = utcnow() + timedelta(hours=1)
    db.session.commit()
    message = sms.text_customer(data["acme_customer"], "on_the_way", "{company}: hi")
    assert (message.status, message.detail) == ("skipped", "Demo company") and len(texting) == 0


class _Reply:
    def __init__(self, body=b""):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_whatsapp_sends_the_text_as_an_approved_template(monkeypatch):
    sent = {}

    def fake_urlopen(request, timeout):
        sent.update(url=request.full_url, auth=request.get_header("Authorization"), body=json.loads(request.data))
        return _Reply(json.dumps({"messages": [{"id": "wamid.1"}]}).encode())

    monkeypatch.setattr(sms.urllib.request, "urlopen", fake_urlopen)
    sender = sms.WhatsAppSender({"WHATSAPP_TOKEN": "tok", "WHATSAPP_PHONE_ID": "1234", "WHATSAPP_TEMPLATE": "service_update", "WHATSAPP_LANGUAGE": "en"})
    assert sender.send("+254712345678", "Acme: Amina is on the way\nfor Pump service") == "wamid.1"
    assert sent["url"] == "https://graph.facebook.com/v21.0/1234/messages" and sent["auth"] == "Bearer tok"
    assert sent["body"]["to"] == "254712345678" and sent["body"]["type"] == "template"
    assert sent["body"]["template"]["name"] == "service_update"
    assert sent["body"]["template"]["components"][0]["parameters"][0]["text"] == "Acme: Amina is on the way for Pump service"  # one line


def test_whatsapp_retries_a_server_error_once_but_not_a_refusal(monkeypatch):
    monkeypatch.setattr(sms, "RETRY_PAUSE", 0)
    config = {"WHATSAPP_TOKEN": "tok", "WHATSAPP_PHONE_ID": "1", "WHATSAPP_TEMPLATE": "t"}
    calls = []

    def flaky(request, timeout):
        calls.append(1)
        if len(calls) == 1:
            raise sms.urllib.error.HTTPError(request.full_url, 503, "down", {}, None)
        return _Reply(json.dumps({"messages": [{"id": "ok"}]}).encode())

    monkeypatch.setattr(sms.urllib.request, "urlopen", flaky)
    assert sms.WhatsAppSender(config).send("+254712345678", "Hi") == "ok" and len(calls) == 2
    calls.clear()

    def refused(request, timeout):
        calls.append(1)
        raise sms.urllib.error.HTTPError(request.full_url, 400, "bad", {}, io.BytesIO(b'{"error":"template not approved"}'))

    monkeypatch.setattr(sms.urllib.request, "urlopen", refused)
    with pytest.raises(RuntimeError, match="refused it \\(400\\)"):
        sms.WhatsAppSender(config).send("+254712345678", "Hi")
    assert len(calls) == 1


def test_whatsapp_needs_its_settings(monkeypatch):
    from app import create_app

    monkeypatch.setenv("SMS_BACKEND", "whatsapp")
    monkeypatch.delenv("WHATSAPP_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="WHATSAPP_TOKEN"):
        create_app({"SQLALCHEMY_DATABASE_URI": "sqlite://", "TESTING": True})


TOKEN = "replies-" + "x" * 24


def test_stop_and_start_replies_from_every_provider(client, app, data, texting):
    app.config["SMS_INBOUND_TOKEN"] = TOKEN
    other = db.session.get(Customer, data["other_customer"])
    other.phone = "+254 712 345 678"  # the same person, a customer of another company too
    db.session.commit()
    url = f"/api/sms/inbound/{TOKEN}"
    assert client.post("/api/sms/inbound/wrong-token-" + "x" * 20, data={"from": "+254712345678", "text": "STOP"}).status_code == 404
    # Africa's Talking: STOP opts the number out everywhere it is texted from this app.
    assert client.post(url, data={"from": "+254712345678", "text": " stop "}).status_code == 200
    assert db.session.get(Customer, data["acme_customer"]).sms_opt_out and db.session.get(Customer, data["other_customer"]).sms_opt_out
    # Twilio: START opts back in, with an empty TwiML answer so nothing is texted back.
    answer = client.post(url, data={"From": "+254712345678", "Body": "START"})
    assert answer.data == b"<Response></Response>" and not db.session.get(Customer, data["acme_customer"]).sms_opt_out
    # WhatsApp: its JSON, and Kiswahili.
    message = {"entry": [{"changes": [{"value": {"messages": [{"from": "254712345678", "type": "text", "text": {"body": "Acha"}}]}}]}]}
    assert client.post(url, json=message).status_code == 200
    assert db.session.get(Customer, data["acme_customer"]).sms_opt_out
    # Anything else, and other numbers, change nothing.
    client.post(url, data={"from": "+254700000678", "text": "START"})
    client.post(url, data={"from": "+254712345678", "text": "start please"})
    assert db.session.get(Customer, data["acme_customer"]).sms_opt_out


def test_whatsapp_checks_the_replies_address_and_it_is_off_without_a_token(client, app):
    assert client.get("/api/sms/inbound/anything").status_code == 404
    app.config["SMS_INBOUND_TOKEN"] = TOKEN
    url = f"/api/sms/inbound/{TOKEN}"
    check = client.get(url, query_string={"hub.mode": "subscribe", "hub.verify_token": TOKEN, "hub.challenge": "1234"})
    assert check.status_code == 200 and check.data == b"1234"
    assert client.get(url, query_string={"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "1234"}).status_code == 403


def test_texts_say_how_to_stop_only_when_replies_are_read(client, app, data, texting):
    assert "STOP" not in sms.text_customer(data["acme_customer"], "on_the_way", "{company}: hi").body
    app.config["SMS_INBOUND_TOKEN"] = TOKEN
    message = sms.text_customer(data["acme_customer"], "on_the_way", "{company}: " + "x" * 600)
    assert message.body.endswith(" Reply STOP to stop these texts.") and len(message.body) <= sms.MAX_LENGTH
