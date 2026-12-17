"""Text messages: managers switch them on and see the month's use; customers can opt out."""
import hmac

from flask import Blueprint, abort, current_app, jsonify, request

from app import db
from app.models.company import Company
from app.models.customer import Customer
from app.services.billing import require_feature
from app.services import rate_limit
from app.services.sms import handle_reply, usage_out
from app.utils.auth import current_user, roles
from app.utils.validation import ValidationError, json_body
from app.i18n import _

bp = Blueprint("sms", __name__)


def flag(data, key):
    if not isinstance(data.get(key), bool):
        raise ValidationError(_("{label} must be one of: {options}", label=key, options="true, false"))
    return data[key]


@bp.get("")
@roles("boss")
def usage():
    user = current_user()
    require_feature(user.company_id, "sms")
    return jsonify(sms=usage_out(db.session.get(Company, user.company_id)))


@bp.patch("")
@roles("boss")
def settings():
    """{enabled}: whether customers get text messages."""
    user = current_user()
    require_feature(user.company_id, "sms")
    company = db.session.get(Company, user.company_id)
    company.sms_enabled = flag(json_body(), "enabled")
    db.session.commit()
    return jsonify(sms=usage_out(company))


@bp.patch("/opt-out")
@roles("customer")
def opt_out():
    """{opt_out}: a customer stops (or starts again) getting text messages."""
    user = current_user()
    customer = Customer.query.filter_by(id=user.customer_id, company_id=user.company_id).first_or_404()
    customer.sms_opt_out = flag(json_body(), "opt_out")
    db.session.commit()
    return jsonify(opt_out=customer.sms_opt_out)


@bp.route("/inbound/<token>", methods=["GET", "POST"])
def inbound(token):
    """Replies to the app's texts, posted by the provider to this secret address (SMS_INBOUND_TOKEN).
    Africa's Talking sends `from` and `text`, Twilio `From` and `Body`, WhatsApp its JSON (and a GET
    to check the address). Only STOP and START words do anything (services/sms.handle_reply)."""
    expected = current_app.config["SMS_INBOUND_TOKEN"]
    if not expected or not hmac.compare_digest(token.encode(), expected.encode()):
        abort(404)
    key = f"sms-inbound:{rate_limit.client_ip()}"
    rate_limit.check(key, setting="SMS_INBOUND_RATE_LIMIT")
    rate_limit.record(key)
    if request.method == "GET":
        # WhatsApp's check of the address: echo its challenge when the token matches.
        if request.args.get("hub.mode") == "subscribe" and hmac.compare_digest(request.args.get("hub.verify_token", "").encode(), expected.encode()):
            return request.args.get("hub.challenge", ""), 200, {"Content-Type": "text/plain"}
        abort(403)
    replies = []
    if request.is_json:
        payload = request.get_json(silent=True) or {}
        for entry in payload.get("entry", []) if isinstance(payload, dict) else []:
            for change in entry.get("changes", []) if isinstance(entry, dict) else []:
                value = change.get("value", {}) if isinstance(change, dict) else {}
                for message in value.get("messages", []) if isinstance(value, dict) else []:
                    if isinstance(message, dict) and message.get("type") == "text":
                        replies.append((message.get("from", ""), (message.get("text") or {}).get("body", "")))
    else:
        form = request.form
        replies.append((form.get("from") or form.get("From") or "", form.get("text") or form.get("Body") or ""))
    for number, body in replies[:20]:
        if isinstance(number, str) and isinstance(body, str) and len(body) <= 160:
            handle_reply(number[:20], body)
    # An empty answer: Twilio sends nothing back, the others only need a 200.
    if "Body" in request.form:
        return "<Response></Response>", 200, {"Content-Type": "text/xml"}
    return jsonify(ok=True)
