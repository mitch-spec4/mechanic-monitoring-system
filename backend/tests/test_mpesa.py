import base64
from datetime import timedelta

import pytest

from app import db
from app.models.invoicing import Invoice, InvoicePayment
from app.models.mpesa import MpesaRequest
from app.services import mpesa

LINES = [{"description": "Service", "quantity": "1", "unit_price": "5000"}]


class Safaricom:
    """Stands in for the network: records each call and answers like Daraja does."""

    def __init__(self):
        self.calls = []
        self.confirms = True  # what the STK query says
        self.accepts = True
        self.silent = False  # no answer to the prompt, as when Safaricom times out

    def __call__(self, method, url, body=None, headers=None):
        self.calls.append((method, url, body, headers or {}))
        if "oauth" in url:
            return 200, {"access_token": "tok-123", "expires_in": "3599"}
        if "processrequest" in url:
            if self.silent:
                return 0, {}
            if not self.accepts:
                return 400, {"errorMessage": "Bad Request - Invalid PhoneNumber"}
            return 200, {"MerchantRequestID": "m-1", "CheckoutRequestID": f"ws_CO_{len(self.calls)}", "ResponseCode": "0"}
        if "stkpushquery" in url:
            return 200, {"ResponseCode": "0", "ResultCode": "0" if self.confirms else "1032"}
        raise AssertionError(url)

    def pushes(self):
        return [c for c in self.calls if "processrequest" in c[1]]


@pytest.fixture
def safaricom(monkeypatch, app):
    fake = Safaricom()
    monkeypatch.setattr(mpesa, "http_json", fake)
    monkeypatch.setattr(mpesa, "RETRY_PAUSE", 0)
    mpesa._tokens.clear()
    app.config["APP_URL"] = "https://pay.example.test"
    return fake


@pytest.fixture
def invoice(client, auth, data):
    boss = auth("boss@acme.test")
    made = client.post("/api/invoicing/invoices", json={"customer_id": data["acme_customer"], "lines": LINES}, headers=boss).get_json()["invoice"]
    return client.post(f"/api/invoicing/invoices/{made['id']}/issue", headers=boss).get_json()["invoice"]


def age_requests():
    """Make every prompt so far old enough that a new one may be sent."""
    for old in MpesaRequest.query.all():
        old.created_at = old.created_at - timedelta(minutes=5)
    db.session.commit()


def switch_on(client, auth, **extra):
    body = {"enabled": True, "environment": "sandbox", "till_type": "paybill", "shortcode": "174379", "consumer_key": "key-abc", "consumer_secret": "secret-xyz", "passkey": "pass-key", **extra}
    return client.put("/api/mpesa/settings", json=body, headers=auth("boss@acme.test"))


def callback(client, token_url, checkout, amount=5000, receipt="QKA1B2C3D4", code=0):
    body = {"Body": {"stkCallback": {"MerchantRequestID": "m-1", "CheckoutRequestID": checkout, "ResultCode": code, "ResultDesc": "ok" if code == 0 else "Request cancelled by user"}}}
    if code == 0:
        body["Body"]["stkCallback"]["CallbackMetadata"] = {"Item": [{"Name": "Amount", "Value": amount}, {"Name": "MpesaReceiptNumber", "Value": receipt}, {"Name": "PhoneNumber", "Value": 254712345678}]}
    return client.post(token_url, json=body)


def pay(client, auth, invoice, amount=5000, email="cust@acme.test", phone="0712 345 678"):
    return client.post(f"/api/mpesa/invoices/{invoice['id']}/pay", json={"phone": phone, "amount": amount}, headers=auth(email))


def prompted(client, auth, invoice, safaricom, **extra):
    switch_on(client, auth)
    response = pay(client, auth, invoice, **extra)
    assert response.status_code == 202, response.get_json()
    push = safaricom.pushes()[-1][2]
    token_url = push["CallBackURL"].replace("https://pay.example.test", "")
    return response.get_json()["request"], push, token_url


def test_settings_are_for_managers_and_secrets_never_come_back(client, auth, data):
    assert client.get("/api/mpesa/settings", headers=auth("cust@acme.test")).status_code == 403
    assert client.get("/api/mpesa/settings", headers=auth("mech@acme.test")).status_code == 403
    saved = switch_on(client, auth)
    assert saved.status_code == 200
    body = saved.get_json()["settings"]
    assert body["enabled"] and body["has_passkey"] and body["has_consumer_key"] and body["has_consumer_secret"]
    assert "secret-xyz" not in saved.get_data(as_text=True) and "pass-key" not in saved.get_data(as_text=True)
    from app.models.mpesa import MpesaSetting

    assert "secret-xyz" not in (MpesaSetting.query.one().consumer_secret_enc or "")  # stored encrypted
    # Blank secrets leave the old ones alone.
    assert client.put("/api/mpesa/settings", json={"passkey": ""}, headers=auth("boss@acme.test")).get_json()["settings"]["has_passkey"] is True


def test_it_cannot_be_switched_on_half_filled_or_live_without_the_server_allowing_it(client, auth, data, app):
    boss = auth("boss@acme.test")
    assert client.put("/api/mpesa/settings", json={"enabled": True, "shortcode": "174379"}, headers=boss).status_code == 400
    assert switch_on(client, auth, environment="production").status_code == 409
    app.config["MPESA_ALLOW_PRODUCTION"] = True
    assert switch_on(client, auth, environment="production").status_code == 200


def test_nothing_is_offered_until_it_is_switched_on(client, auth, data, invoice, safaricom):
    assert invoice["mpesa"] is False
    assert pay(client, auth, invoice).status_code == 409
    assert safaricom.calls == []
    switch_on(client, auth)
    assert client.get(f"/api/invoicing/invoices/{invoice['id']}", headers=auth("cust@acme.test")).get_json()["invoice"]["mpesa"] is True


def test_the_prompt_asks_safaricom_for_the_right_amount_and_phone(client, auth, data, invoice, safaricom):
    pending, push, _url = prompted(client, auth, invoice, safaricom, amount=2000)
    assert pending["status"] == "pending"
    assert push["Amount"] == 2000 and push["PhoneNumber"] == "254712345678" and push["PartyA"] == "254712345678"
    assert push["BusinessShortCode"] == "174379" and push["TransactionType"] == "CustomerPayBillOnline" and push["AccountReference"] == invoice["number"]
    assert base64.b64decode(push["Password"]).decode() == f"174379pass-key{push['Timestamp']}"
    assert safaricom.pushes()[0][3]["Authorization"] == "Bearer tok-123"
    assert push["CallBackURL"].startswith("https://pay.example.test/api/mpesa/callback/") and len(push["CallBackURL"]) > 80


def test_a_confirmed_payment_is_recorded_once(client, auth, data, invoice, safaricom):
    pending, push, url = prompted(client, auth, invoice, safaricom)
    checkout = MpesaRequest.query.one().checkout_request_id
    assert callback(client, url, checkout).get_json() == {"ResultCode": 0, "ResultDesc": "Accepted"}
    payment = InvoicePayment.query.one()
    assert (payment.amount_cents, payment.method, payment.reference, payment.recorded_by_name) == (500000, "M-Pesa", "QKA1B2C3D4", "M-Pesa")
    seen = client.get(f"/api/invoicing/invoices/{invoice['id']}", headers=auth("cust@acme.test")).get_json()["invoice"]
    assert seen["payment_status"] == "Paid" and seen["balance_cents"] == 0
    assert client.get(f"/api/mpesa/requests/{pending['id']}", headers=auth("cust@acme.test")).get_json()["request"]["status"] == "paid"
    # Safaricom sends it again: nothing changes.
    callback(client, url, checkout)
    assert InvoicePayment.query.count() == 1


def test_what_does_not_line_up_is_held_not_credited(client, auth, data, invoice, safaricom):
    from app.models.notification import Notification

    # The wrong amount.
    _p, _push, url = prompted(client, auth, invoice, safaricom)
    callback(client, url, MpesaRequest.query.one().checkout_request_id, amount=1)
    assert MpesaRequest.query.one().status == "needs_review" and InvoicePayment.query.count() == 0
    assert "M-Pesa payment needs a look" in [n.title for n in Notification.query.filter_by(user_id=data["boss"]).all()]


def test_a_callback_safaricom_does_not_back_up_is_not_believed(client, auth, data, invoice, safaricom):
    _p, _push, url = prompted(client, auth, invoice, safaricom)
    safaricom.confirms = False
    callback(client, url, MpesaRequest.query.one().checkout_request_id)
    assert MpesaRequest.query.one().status == "needs_review" and InvoicePayment.query.count() == 0


def test_forged_and_stray_callbacks_do_nothing(client, auth, data, invoice, safaricom):
    _p, _push, url = prompted(client, auth, invoice, safaricom)
    checkout = MpesaRequest.query.one().checkout_request_id
    assert callback(client, "/api/mpesa/callback/not-the-token", checkout).status_code == 200
    assert callback(client, url, "ws_CO_somebody_elses").status_code == 200
    assert client.post(url, data="not json", content_type="text/plain").status_code == 200
    assert InvoicePayment.query.count() == 0 and MpesaRequest.query.one().status == "pending"


def test_a_cancelled_prompt_is_a_failed_one(client, auth, data, invoice, safaricom):
    pending, _push, url = prompted(client, auth, invoice, safaricom)
    callback(client, url, MpesaRequest.query.one().checkout_request_id, code=1032)
    answer = client.get(f"/api/mpesa/requests/{pending['id']}", headers=auth("cust@acme.test")).get_json()["request"]
    assert answer["status"] == "failed" and "cancelled" in answer["message"]
    assert InvoicePayment.query.count() == 0


def test_a_receipt_can_only_be_credited_once(client, auth, data, invoice, safaricom):
    boss = auth("boss@acme.test")
    _p, _push, url = prompted(client, auth, invoice, safaricom, amount=1000)
    callback(client, url, MpesaRequest.query.one().checkout_request_id, amount=1000, receipt="RCPT1")
    # A second prompt carrying the very same receipt (a replay) is held.
    age_requests()
    assert pay(client, auth, invoice, amount=1000).status_code == 202
    second = MpesaRequest.query.filter_by(status="pending").one()
    second_url = safaricom.pushes()[-1][2]["CallBackURL"].replace("https://pay.example.test", "")
    callback(client, second_url, second.checkout_request_id, amount=1000, receipt="RCPT1")
    db.session.expire_all()
    assert InvoicePayment.query.count() == 1 and MpesaRequest.query.filter_by(status="needs_review").count() == 1
    assert client.get(f"/api/invoicing/invoices/{invoice['id']}", headers=boss).get_json()["invoice"]["paid_cents"] == 100000


def test_an_invoice_paid_another_way_meanwhile_holds_the_late_money(client, auth, data, invoice, safaricom):
    _p, _push, url = prompted(client, auth, invoice, safaricom)
    client.post(f"/api/invoicing/invoices/{invoice['id']}/payments", json={"amount": "5000", "method": "Cash"}, headers=auth("boss@acme.test"))
    callback(client, url, MpesaRequest.query.one().checkout_request_id)
    assert MpesaRequest.query.one().status == "needs_review" and InvoicePayment.query.count() == 1


def test_who_may_ask_and_for_how_much(client, auth, data, invoice, safaricom):
    switch_on(client, auth)
    assert pay(client, auth, invoice, amount=5001).status_code == 409  # more than owed
    assert pay(client, auth, invoice, amount=0).status_code == 400
    assert pay(client, auth, invoice, phone="12345").status_code == 400
    assert pay(client, auth, invoice, phone="+44 7700 900123").status_code == 400  # not a Kenyan number
    assert pay(client, auth, invoice, email="boss@other.test").status_code == 404
    assert pay(client, auth, invoice, email="mech@acme.test").status_code == 403
    assert client.post(f"/api/mpesa/invoices/{invoice['id']}/pay", json={"phone": "0712345678", "amount": 10}).status_code == 401
    assert safaricom.pushes() == []
    # A draft isn't payable.
    draft = client.post("/api/invoicing/invoices", json={"customer_id": data["acme_customer"], "lines": LINES}, headers=auth("boss@acme.test")).get_json()["invoice"]
    assert pay(client, auth, draft).status_code == 404


def test_a_second_prompt_waits_and_a_refused_one_is_marked_failed(client, auth, data, invoice, safaricom):
    switch_on(client, auth)
    assert pay(client, auth, invoice, amount=100).status_code == 202
    assert pay(client, auth, invoice, amount=100).status_code == 409  # just sent
    safaricom.accepts = False
    age_requests()
    assert pay(client, auth, invoice, amount=100).status_code == 502
    assert MpesaRequest.query.filter_by(status="failed").count() == 1


def test_prompts_are_rate_limited(client, auth, data, invoice, safaricom, app):
    switch_on(client, auth)
    app.config.update(RATELIMIT_ENABLED=True, MPESA_RATE_LIMIT="2 per minute")
    safaricom.accepts = False  # each fails fast, so none blocks the next
    codes = [pay(client, auth, invoice, amount=1).status_code for _ in range(3)]
    assert codes[:2] == [502, 502] and codes[2] == 429


def test_the_site_must_have_an_https_address(client, auth, data, invoice, safaricom, app):
    switch_on(client, auth)
    app.config["APP_URL"] = "http://localhost"
    assert pay(client, auth, invoice).status_code == 409


def test_a_prompt_safaricom_never_answered_can_still_be_credited_by_its_callback(client, auth, data, invoice, safaricom):
    safaricom.silent = True
    switch_on(client, auth)
    response = pay(client, auth, invoice)
    assert response.status_code == 202 and response.get_json()["request"]["status"] == "pending"
    pending = MpesaRequest.query.one()
    assert pending.checkout_request_id is None and pending.status == "pending"
    token_url = "/api/mpesa/callback/" + "x"  # a wrong token does nothing
    callback(client, token_url, "ws_CO_late")
    assert MpesaRequest.query.one().status == "pending" and InvoicePayment.query.count() == 0
    # The real callback arrives later with the checkout id Safaricom never gave us.
    real_token = safaricom.pushes()[-1][2]["CallBackURL"].replace("https://pay.example.test", "")
    callback(client, real_token, "ws_CO_late")
    assert InvoicePayment.query.one().reference == "QKA1B2C3D4" and MpesaRequest.query.one().status == "paid"


def test_what_safaricom_really_answers_is_understood(client, auth, data, invoice, safaricom, monkeypatch):
    """The shapes below were captured from Safaricom's sandbox: a prompt accepted, then asked about
    for a phone that couldn't be reached (a result code of 1037, as text, is not a payment)."""
    real = {
        "processrequest": (200, {"MerchantRequestID": "135b-4679-8ea6-1c3dca88c6a42960709", "CheckoutRequestID": "ws_CO_021220261218538708374149", "ResponseCode": "0", "ResponseDescription": "Success. Request accepted for processing", "CustomerMessage": "Success. Request accepted for processing"}),
        "stkpushquery": (200, {"ResponseCode": "0", "ResponseDescription": "The service request has been accepted successfully", "MerchantRequestID": "135b-4679-8ea6-1c3dca88c6a42960709", "CheckoutRequestID": "ws_CO_021220261218538708374149", "ResultCode": "1037", "ResultDesc": "DS timeout user cannot be reached."}),
    }
    monkeypatch.setattr(mpesa, "http_json", lambda method, url, body=None, headers=None: (200, {"access_token": "t"}) if "oauth" in url else next(v for k, v in real.items() if k in url))
    switch_on(client, auth)
    assert pay(client, auth, invoice).status_code == 202
    pending = MpesaRequest.query.one()
    assert pending.checkout_request_id == "ws_CO_021220261218538708374149"
    assert mpesa._confirmed_by_safaricom(mpesa.setting_for(data["acme"]), pending.checkout_request_id) is False


def test_the_token_is_kept_between_prompts(client, auth, data, invoice, safaricom):
    switch_on(client, auth)
    pay(client, auth, invoice, amount=100)
    age_requests()
    pay(client, auth, invoice, amount=100)
    assert len([c for c in safaricom.calls if "oauth" in c[1]]) == 1 and len(safaricom.pushes()) == 2


def test_a_busy_gateway_is_told_plainly_and_nothing_is_started(client, auth, data, invoice, safaricom, monkeypatch):
    real = safaricom.__call__
    monkeypatch.setattr(mpesa, "http_json", lambda method, url, body=None, headers=None: (429, {"fault": {"faultstring": "Spike arrest violation"}}) if "processrequest" in url else real(method, url, body, headers))
    switch_on(client, auth)
    refused = pay(client, auth, invoice)
    assert refused.status_code == 503 and "busy" in refused.get_json()["error"]
    assert MpesaRequest.query.one().status == "failed" and InvoicePayment.query.count() == 0


def test_a_busy_gateway_when_checking_a_payment_is_asked_again_then_held(client, auth, data, invoice, safaricom, monkeypatch):
    _p, _push, url = prompted(client, auth, invoice, safaricom)
    checkout = MpesaRequest.query.one().checkout_request_id
    answers = [(429, {}), (0, {}), (200, {"ResponseCode": "0", "ResultCode": "0"})]
    original = mpesa.http_json
    monkeypatch.setattr(mpesa, "http_json", lambda method, url, body=None, headers=None: answers.pop(0) if "stkpushquery" in url else original(method, url, body, headers))
    callback(client, url, checkout)
    assert InvoicePayment.query.count() == 1 and MpesaRequest.query.one().status == "paid"  # the third answer was yes


def test_when_safaricom_cannot_be_asked_at_all_the_payment_is_held_for_review(client, auth, data, invoice, safaricom, monkeypatch):
    _p, _push, url = prompted(client, auth, invoice, safaricom)
    checkout = MpesaRequest.query.one().checkout_request_id
    original = mpesa.http_json
    monkeypatch.setattr(mpesa, "http_json", lambda method, url, body=None, headers=None: (429, {}) if "stkpushquery" in url else original(method, url, body, headers))
    callback(client, url, checkout)
    assert MpesaRequest.query.one().status == "needs_review" and InvoicePayment.query.count() == 0
