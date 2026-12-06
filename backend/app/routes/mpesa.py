"""M-Pesa: a company's Daraja details, the "pay by M-Pesa" prompt, and Safaricom's callback."""
from flask import Blueprint, current_app, jsonify, request

from app import db
from app.i18n import N_, _
from app.models.invoicing import Invoice
from app.models.mpesa import MpesaRequest, MpesaSetting
from app.models.company import Company
from app.services import audit, mpesa, rate_limit, two_factor
from app.services.invoicing import payment_sums, totals
from app.services.sms import phone_number
from app.utils.auth import current_user, require_permission, roles
from app.utils.validation import ValidationError, choice, integer, json_body, text

bp = Blueprint("mpesa", __name__)
ACCEPTED = {"ResultCode": 0, "ResultDesc": "Accepted"}


def settings_out(setting):
    return {
        "enabled": bool(setting and setting.enabled),
        "environment": setting.environment if setting else "sandbox",
        "till_type": setting.till_type if setting else "paybill",
        "shortcode": setting.shortcode if setting else None,
        # The secrets are never sent back: only whether they're set.
        "has_consumer_key": bool(setting and setting.consumer_key_enc),
        "has_consumer_secret": bool(setting and setting.consumer_secret_enc),
        "has_passkey": bool(setting and setting.passkey_enc),
        "production_allowed": bool(current_app.config.get("MPESA_ALLOW_PRODUCTION")),
        "callback_base": f"{current_app.config['APP_URL']}/api/mpesa/callback/",
    }


@bp.get("/settings")
@roles("boss")
def get_settings():
    return jsonify(settings=settings_out(mpesa.setting_for(current_user().company_id)))


@bp.put("/settings")
@roles("boss")
def save_settings():
    user = current_user()
    setting = mpesa.setting_for(user.company_id) or MpesaSetting(company_id=user.company_id)
    data = json_body()
    environment = choice(data, "environment", ("sandbox", "production"), "Environment", default=setting.environment or "sandbox")
    if environment == "production" and not current_app.config.get("MPESA_ALLOW_PRODUCTION"):
        raise ValidationError(_("Live M-Pesa isn't switched on for this server yet. Use the sandbox until the site's owner allows it."), 409)
    setting.environment = environment
    setting.till_type = choice(data, "till_type", ("paybill", "till"), "Type", default=setting.till_type or "paybill")
    if "shortcode" in data:
        code = text(data, "shortcode", N_("Shortcode"), max_length=10)
        if code and not code.isdigit():
            raise ValidationError(_("The shortcode is digits only"))
        setting.shortcode = code
    # A secret is replaced only when a new one is sent; blank leaves it as it was.
    for field, column, label in (("consumer_key", "consumer_key_enc", N_("Consumer key")), ("consumer_secret", "consumer_secret_enc", N_("Consumer secret")), ("passkey", "passkey_enc", N_("Passkey"))):
        value = text(data, field, label, max_length=300)
        if value:
            setattr(setting, column, two_factor.encrypt_secret(value))
    if "enabled" in data:
        if not isinstance(data["enabled"], bool):
            raise ValidationError(_("{label} must be true or false", label=_("Enabled")))
        if data["enabled"] and not (setting.shortcode and setting.consumer_key_enc and setting.consumer_secret_enc and setting.passkey_enc):
            raise ValidationError(_("Fill in the shortcode, consumer key, consumer secret and passkey first."))
        setting.enabled = data["enabled"]
    db.session.add(setting)
    audit.record("mpesa_settings_changed", user=user, detail=f"{setting.environment} {'on' if setting.enabled else 'off'}")
    db.session.commit()
    return jsonify(settings=settings_out(setting))


def request_out(pending):
    return {"id": pending.id, "status": pending.status, "amount_cents": pending.amount_cents, "receipt": pending.receipt if pending.status == "paid" else None, "message": pending.result_desc if pending.status != "paid" else None}


@bp.post("/invoices/<int:invoice_id>/pay")
@roles("boss", "customer")
def pay(invoice_id):
    """Send an M-Pesa prompt to a phone for some or all of what an invoice still owes."""
    user = current_user()
    require_permission(user, "billing")
    invoice = Invoice.query.filter_by(id=invoice_id, company_id=user.company_id, status="Issued").first()
    if not invoice or (user.role == "customer" and invoice.customer_id != user.customer_id):
        raise ValidationError(_("Not found"), 404)
    if not mpesa.available(user.company_id):
        raise ValidationError(_("M-Pesa payments aren't switched on for this company."), 409)
    keys = (f"mpesa-user:{user.id}", f"mpesa-company:{user.company_id}")
    rate_limit.check(*keys, setting="MPESA_RATE_LIMIT")
    data = json_body()
    company = db.session.get(Company, user.company_id)
    phone = phone_number(str(data.get("phone") or ""), company.currency)
    if not phone or not phone.startswith("+254"):
        raise ValidationError(_("Enter a Kenyan phone number, like 0712 345 678."))
    shillings = integer(data, "amount", "Amount", required=True, minimum=1)
    balance = totals(invoice)["total_cents"] - payment_sums([invoice.id]).get(invoice.id, 0)
    if shillings * 100 > balance:
        raise ValidationError(_("That is more than the balance still owed."), 409)
    rate_limit.record(*keys)
    pending = mpesa.start_payment(invoice, user, phone.lstrip("+"), shillings * 100)
    return jsonify(request=request_out(pending)), 202


@bp.get("/requests/<int:request_id>")
@roles("boss", "customer")
def status(request_id):
    user = current_user()
    require_permission(user, "billing")
    pending = MpesaRequest.query.filter_by(id=request_id, company_id=user.company_id).first()
    invoice = db.session.get(Invoice, pending.invoice_id) if pending else None
    if not pending or not invoice or (user.role == "customer" and invoice.customer_id != user.customer_id):
        raise ValidationError(_("Not found"), 404)
    return jsonify(request=request_out(pending))


@bp.post("/callback/<token>")
def callback(token):
    """Safaricom's answer. Always "accepted" (it retries otherwise); what is believed is decided in the service."""
    rate_limit.check(f"mpesa-callback:{rate_limit.client_ip()}", setting="MPESA_CALLBACK_RATE_LIMIT")
    rate_limit.record(f"mpesa-callback:{rate_limit.client_ip()}")
    payload = request.get_json(silent=True)
    if len(token) <= 64 and isinstance(payload, dict):
        mpesa.handle_callback(token, payload)
    return jsonify(ACCEPTED)
