"""Customers paying a company's invoice with M-Pesa (Safaricom Daraja "STK push").

Every company uses its own Daraja details, so the money goes straight to its own paybill or till;
the platform never holds it. Nothing here runs until the company switches it on, and production
also needs MPESA_ALLOW_PRODUCTION=1 on the server.

How a payment is trusted: the callback Safaricom sends is NOT believed on its own. Its address holds
a random token only we and Safaricom know; the amount must match what we asked for; Safaricom is
then asked directly (STK query) whether the payment happened; and the M-Pesa receipt number can be
credited once. Only then is a payment recorded on the invoice. Anything that doesn't line up is
held as "needs_review" and the managers are told; nothing is credited or lost silently.

Not yet run against Safaricom: the tests use a stand-in for the network. Try it in the sandbox with
real sandbox details before switching on production."""
import base64
import hashlib
import json
import secrets
import urllib.error
import urllib.request
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from flask import current_app

from app import db
from app.i18n import N_, _
from app.models.invoicing import Invoice, InvoicePayment
from app.models.mpesa import MpesaRequest, MpesaSetting
from app.models.user import User
from app.services import audit, two_factor
from app.services.invoicing import payment_sums, totals
from app.services.notifications import notify, notify_bosses
from app.utils.time import utcnow
from app.utils.validation import ValidationError

BASES = {"sandbox": "https://sandbox.safaricom.co.ke", "production": "https://api.safaricom.co.ke"}
TIMEOUT_SECONDS = 8
RETRY_AFTER = timedelta(minutes=2)  # a prompt that long unanswered doesn't block asking again


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def setting_for(company_id):
    return MpesaSetting.query.filter_by(company_id=company_id).first()


def available(company_id):
    """Whether customers of this company can be offered "Pay with M-Pesa"."""
    setting = setting_for(company_id)
    if not setting or not setting.enabled or not (setting.shortcode and setting.consumer_key_enc and setting.consumer_secret_enc and setting.passkey_enc):
        return False
    return setting.environment == "sandbox" or bool(current_app.config.get("MPESA_ALLOW_PRODUCTION"))


def http_json(method, url, body=None, headers=None):
    """One call to Safaricom: (status code, parsed JSON or {}). Kept in one place so tests replace it."""
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310 (fixed https hosts)
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.loads(error.read() or b"{}")
        except ValueError:
            return error.code, {}
    except (urllib.error.URLError, TimeoutError, ValueError):
        return 0, {}


def _secret(stored):
    return two_factor.decrypt_secret(stored)


def access_token(setting):
    pair = base64.b64encode(f"{_secret(setting.consumer_key_enc)}:{_secret(setting.consumer_secret_enc)}".encode()).decode()
    status, answer = http_json("GET", f"{BASES[setting.environment]}/oauth/v1/generate?grant_type=client_credentials", headers={"Authorization": f"Basic {pair}"})
    token = answer.get("access_token") if status == 200 else None
    if not token:
        raise ValidationError(_("M-Pesa isn't reachable right now. Try again, or pay another way."), 502)
    return token


def _credentials(setting, now):
    stamp = now.strftime("%Y%m%d%H%M%S")
    password = base64.b64encode(f"{setting.shortcode}{_secret(setting.passkey_enc)}{stamp}".encode()).decode()
    return stamp, password


def callback_url(token):
    base = current_app.config["APP_URL"]
    if not base.startswith("https://"):
        raise ValidationError(_("M-Pesa needs the site's https address (APP_URL) to be set."), 409)
    return f"{base}/api/mpesa/callback/{token}"


def start_payment(invoice, user, phone, amount_cents):
    """Send the prompt to the customer's phone and remember it. The caller checked who may pay."""
    setting = setting_for(invoice.company_id)
    now = utcnow()
    recent = MpesaRequest.query.filter(MpesaRequest.invoice_id == invoice.id, MpesaRequest.status == "pending", MpesaRequest.created_at > now - RETRY_AFTER).first()
    if recent:
        raise ValidationError(_("A payment prompt was just sent for this invoice. Check the phone, or wait a minute."), 409)
    token = secrets.token_urlsafe(32)
    pending = MpesaRequest(company_id=invoice.company_id, invoice_id=invoice.id, requested_by=user.id, phone=phone, amount_cents=amount_cents, token_hash=digest(token))
    db.session.add(pending)
    db.session.flush()
    stamp, password = _credentials(setting, now)
    status, answer = http_json(
        "POST",
        f"{BASES[setting.environment]}/mpesa/stkpush/v1/processrequest",
        {
            "BusinessShortCode": setting.shortcode,
            "Password": password,
            "Timestamp": stamp,
            "TransactionType": "CustomerBuyGoodsOnline" if setting.till_type == "till" else "CustomerPayBillOnline",
            "Amount": amount_cents // 100,
            "PartyA": phone,
            "PartyB": setting.shortcode,
            "PhoneNumber": phone,
            "CallBackURL": callback_url(token),
            "AccountReference": (invoice.number or "")[:12],
            "TransactionDesc": "Invoice"[:13],
        },
        {"Authorization": f"Bearer {access_token(setting)}"},
    )
    if status != 200 or str(answer.get("ResponseCode")) != "0" or not answer.get("CheckoutRequestID"):
        pending.status = "failed"
        pending.result_desc = str(answer.get("errorMessage") or answer.get("ResponseDescription") or "Not accepted")[:200]
        pending.resulted_at = now
        db.session.commit()
        raise ValidationError(_("M-Pesa didn't accept the request. Check the phone number and try again."), 502)
    pending.merchant_request_id = answer.get("MerchantRequestID")
    pending.checkout_request_id = answer["CheckoutRequestID"]
    db.session.commit()
    return pending


def _confirmed_by_safaricom(setting, checkout_id):
    stamp, password = _credentials(setting, utcnow())
    status, answer = http_json(
        "POST",
        f"{BASES[setting.environment]}/mpesa/stkpushquery/v1/query",
        {"BusinessShortCode": setting.shortcode, "Password": password, "Timestamp": stamp, "CheckoutRequestID": checkout_id},
        {"Authorization": f"Bearer {access_token(setting)}"},
    )
    return status == 200 and str(answer.get("ResultCode")) == "0"


def _hold_for_review(pending, reason):
    pending.status = "needs_review"
    pending.result_desc = reason[:200]
    pending.resulted_at = utcnow()
    notify_bosses(pending.company_id, N_("M-Pesa payment needs a look"), N_("An M-Pesa payment couldn't be matched safely ({reason}). Check your M-Pesa statement against the invoice."), "info", (), reason=reason)
    db.session.commit()


def handle_callback(token, payload):
    """Safaricom's answer about one prompt. Idempotent: the same callback twice changes nothing."""
    pending = MpesaRequest.query.filter_by(token_hash=digest(token or "")).with_for_update().first()
    if not pending or pending.status != "pending":
        return
    result = (payload.get("Body") or {}).get("stkCallback") or {}
    if str(result.get("CheckoutRequestID")) != str(pending.checkout_request_id):
        return
    if str(result.get("ResultCode")) != "0":
        pending.status = "failed"
        pending.result_desc = str(result.get("ResultDesc") or "Not paid")[:200]
        pending.resulted_at = utcnow()
        db.session.commit()
        return
    items = {item.get("Name"): item.get("Value") for item in (result.get("CallbackMetadata") or {}).get("Item", []) if isinstance(item, dict)}
    receipt = str(items.get("MpesaReceiptNumber") or "").strip()[:30]
    try:
        paid_cents = int((Decimal(str(items.get("Amount"))) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    except Exception:  # noqa: BLE001
        paid_cents = None
    setting = setting_for(pending.company_id)
    if not receipt or paid_cents != pending.amount_cents:
        return _hold_for_review(pending, "amount or receipt didn't match")
    if MpesaRequest.query.filter(MpesaRequest.receipt == receipt).first():
        return _hold_for_review(pending, "receipt already used")
    if not setting or not _confirmed_by_safaricom(setting, pending.checkout_request_id):
        return _hold_for_review(pending, "Safaricom didn't confirm it")
    invoice = Invoice.query.filter_by(id=pending.invoice_id).with_for_update().first()
    balance = totals(invoice)["total_cents"] - payment_sums([invoice.id]).get(invoice.id, 0)
    if invoice.status != "Issued" or pending.amount_cents > balance:
        pending.receipt = receipt
        return _hold_for_review(pending, "invoice no longer owes this much")
    db.session.add(InvoicePayment(company_id=invoice.company_id, invoice_id=invoice.id, amount_cents=pending.amount_cents, method="M-Pesa", reference=receipt, paid_on=utcnow().date(), note="M-Pesa prompt", recorded_by_name="M-Pesa"))
    pending.status, pending.receipt, pending.resulted_at = "paid", receipt, utcnow()
    audit.record("payment_recorded", company_id=invoice.company_id, detail=f"{invoice.number} {pending.amount_cents} M-Pesa")
    for person in User.query.filter_by(customer_id=invoice.customer_id, role="customer", removed_at=None).all():
        notify(person.id, N_("Payment received"), N_("Thank you: a payment on invoice {number} was recorded."), "info", (), number=invoice.number)
    db.session.commit()
