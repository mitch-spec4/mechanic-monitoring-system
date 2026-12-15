"""Text messages to customers, behind one small interface chosen by SMS_BACKEND:

- log: development and tests. Messages are written to the server log instead of being sent (and
  the last few kept in memory for the tests). Nothing is paid for.
- africastalking: Africa's Talking (SMS_USERNAME, SMS_API_KEY, optional SMS_SENDER).
- twilio: Twilio (TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, SMS_SENDER as the from number).

A message goes only when the company has switched text messages on and its plan includes them,
the customer hasn't opted out, they have a phone number that can be read, and the company hasn't
reached its plan's monthly cap. Every message, sent or held back, is logged (SmsMessage). Demo
companies never send.
"""
import base64
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from flask import current_app

from app import db
from app.models.company import Company
from app.models.customer import Customer
from app.models.sms import SmsMessage
from app.models.user import User
from app.services.billing import has_feature, subscription_for
from app.services.plans import PLANS
from app.i18n import _, local_time, speaking

RETRY_PAUSE = 2  # seconds before a server error is tried once more

BACKENDS = ("log", "africastalking", "twilio", "whatsapp")
# Country codes for numbers written the local way (0712 345678), by the company's currency.
COUNTRY_CODES = {"KES": "254", "TZS": "255", "UGX": "256", "RWF": "250", "NGN": "234", "GHS": "233", "ZAR": "27"}
MAX_LENGTH = 480
# Values that are words to translate (a visit's kind), not names.
TRANSLATED = ("visit",)


class LogSender:
    name = "log"

    def __init__(self):
        self.outbox = deque(maxlen=50)

    def send(self, to, body):
        self.outbox.append({"to": to, "body": body})
        current_app.logger.warning("SMS not sent (SMS_BACKEND=log)\nTo: %s\n\n%s", to, body)
        return "logged"


class AfricasTalkingSender:
    name = "africastalking"
    URL = "https://api.africastalking.com/version1/messaging"

    def __init__(self, config):
        self.username = config["SMS_USERNAME"]
        self.api_key = config["SMS_API_KEY"]
        self.sender = config.get("SMS_SENDER")

    def send(self, to, body):
        fields = {"username": self.username, "to": to, "message": body}
        if self.sender:
            fields["from"] = self.sender
        request = urllib.request.Request(
            self.URL,
            data=urllib.parse.urlencode(fields).encode(),
            headers={"apiKey": self.api_key, "Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"},
        )
        with urllib.request.urlopen(request, timeout=15) as response:
            answer = json.loads(response.read() or b"{}")
        recipients = answer.get("SMSMessageData", {}).get("Recipients", [])
        if not recipients or recipients[0].get("status") not in ("Success", "Sent", "Queued"):
            raise RuntimeError(f"Africa's Talking refused it: {recipients[0].get('status') if recipients else answer}")
        return recipients[0].get("messageId", "")


class TwilioSender:
    name = "twilio"

    def __init__(self, config):
        self.sid = config["TWILIO_ACCOUNT_SID"]
        self.token = config["TWILIO_AUTH_TOKEN"]
        self.sender = config["SMS_SENDER"]

    def send(self, to, body):
        request = urllib.request.Request(
            f"https://api.twilio.com/2010-04-01/Accounts/{urllib.parse.quote(self.sid)}/Messages.json",
            data=urllib.parse.urlencode({"To": to, "From": self.sender, "Body": body}).encode(),
            headers={"Authorization": "Basic " + base64.b64encode(f"{self.sid}:{self.token}".encode()).decode()},
        )
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.loads(response.read() or b"{}").get("sid", "")


class WhatsAppSender:
    """WhatsApp Business Cloud API. Messages a business starts must use a template your Meta account has
    approved, with one body variable ({{1}}) that receives the whole text; WHATSAPP_TEMPLATE names it."""

    name = "whatsapp"

    def __init__(self, config):
        self.token = config["WHATSAPP_TOKEN"]
        self.phone_id = config["WHATSAPP_PHONE_ID"]
        self.template = config["WHATSAPP_TEMPLATE"]
        self.language = config.get("WHATSAPP_LANGUAGE") or "en"

    def send(self, to, body):
        # A template variable can't hold line breaks, tabs or long runs of spaces.
        text = " ".join(body.split())[:1000]
        payload = {
            "messaging_product": "whatsapp",
            "to": to.lstrip("+"),
            "type": "template",
            "template": {"name": self.template, "language": {"code": self.language}, "components": [{"type": "body", "parameters": [{"type": "text", "text": text}]}]},
        }
        request = urllib.request.Request(
            f"https://graph.facebook.com/v21.0/{urllib.parse.quote(self.phone_id)}/messages",
            data=json.dumps(payload).encode(),
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
        )
        for attempt in (0, 1):
            try:
                with urllib.request.urlopen(request, timeout=15) as response:
                    answer = json.loads(response.read() or b"{}")
                break
            except urllib.error.HTTPError as error:
                # A refusal (bad number, template not approved) is final; a server error is tried once more.
                if error.code < 500 or attempt:
                    detail = error.read()[:200].decode("utf-8", "replace")
                    raise RuntimeError(f"WhatsApp refused it ({error.code}): {detail}") from None
            except (urllib.error.URLError, TimeoutError):
                if attempt:
                    raise
            time.sleep(RETRY_PAUSE)
        messages = answer.get("messages") or []
        if not messages:
            raise RuntimeError(f"WhatsApp gave no message id: {str(answer)[:200]}")
        return messages[0].get("id", "")


def init_sms(app):
    backend = app.config["SMS_BACKEND"]
    if backend == "africastalking":
        app.extensions["sms"] = AfricasTalkingSender(app.config)
    elif backend == "twilio":
        app.extensions["sms"] = TwilioSender(app.config)
    elif backend == "whatsapp":
        app.extensions["sms"] = WhatsAppSender(app.config)
    else:
        app.extensions["sms"] = LogSender()


def sender():
    return current_app.extensions["sms"]


def phone_number(raw, currency):
    """+2547... from "0712 345 678" (the company's country) or "+254 712..."; None if unreadable."""
    if not raw:
        return None
    digits = re.sub(r"[\s().-]", "", raw)
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    if digits.startswith("+"):
        return digits if re.fullmatch(r"\+\d{8,15}", digits) else None
    code = COUNTRY_CODES.get(currency)
    if code and re.fullmatch(r"0\d{9}", digits):
        return f"+{code}{digits[1:]}"
    return None


def monthly_cap(company_id):
    subscription = subscription_for(company_id)
    plan = PLANS.get(subscription.plan) if subscription else PLANS["business"]
    return plan.get("sms_month", 0) if plan else 0


def month_start(company):
    local = datetime.now(timezone.utc).astimezone(ZoneInfo(company.timezone))
    start = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(timezone.utc).replace(tzinfo=None)


def used_this_month(company):
    return SmsMessage.query.filter(SmsMessage.company_id == company.id, SmsMessage.status == "sent", SmsMessage.created_at >= month_start(company)).count()


def customer_language(company, customer):
    person = User.query.filter_by(customer_id=customer.id, role="customer", removed_at=None).first()
    return person.language if person and person.language else company.language


def text_customer(customer_id, kind, template, **values):
    """Text a customer, in their language, if everything allows it; logged either way. Returns
    the SmsMessage, or None when the company doesn't use text messages at all."""
    customer = db.session.get(Customer, customer_id) if customer_id else None
    if not customer:
        return None
    company = db.session.get(Company, customer.company_id)
    if not company or not company.sms_enabled or not has_feature(company.id, "sms"):
        return None
    with speaking(customer_language(company, customer)):
        # Times on the company's clock, and words like the visit's kind, in the customer's language.
        written = {key: local_time(value, company.timezone) if isinstance(value, datetime) else _(value) if key in TRANSLATED else value for key, value in values.items()}
        # Say how to stop, but only when replies are read (SMS_INBOUND_TOKEN): never a promise the app can't keep.
        stop = " " + _("Reply STOP to stop these texts.") if current_app.config.get("SMS_INBOUND_TOKEN") else ""
        body = _(template, company=company.name, **written)[: MAX_LENGTH - len(stop)] + stop
    message = SmsMessage(company_id=company.id, customer_id=customer.id, kind=kind, body=body)
    message.to = phone_number(customer.phone, company.currency)
    if customer.sms_opt_out:
        message.status, message.detail = "skipped", "Opted out"
    elif not message.to:
        message.status, message.detail = "skipped", "No phone number that can be texted"
    elif company.is_demo:
        message.status, message.detail = "skipped", "Demo company"
    elif used_this_month(company) >= monthly_cap(company.id):
        message.status, message.detail = "skipped", "Monthly limit reached"
    else:
        try:
            message.detail = str(sender().send(message.to, body))[:200]
            message.status = "sent"
        except (urllib.error.URLError, OSError, RuntimeError, ValueError) as problem:
            current_app.logger.exception("Could not send a text message")
            message.status, message.detail = "failed", str(problem)[:200]
    db.session.add(message)
    return message


def usage_out(company):
    recent = SmsMessage.query.filter_by(company_id=company.id).order_by(SmsMessage.created_at.desc(), SmsMessage.id.desc()).limit(50).all()
    names = {c.id: c.name for c in Customer.query.filter(Customer.id.in_({m.customer_id for m in recent if m.customer_id} or {0})).all()}
    return {
        "enabled": company.sms_enabled,
        "used": used_this_month(company),
        "limit": monthly_cap(company.id),
        "backend": sender().name,
        "recent": [
            {
                "id": m.id,
                "customer": names.get(m.customer_id),
                "to": m.to,
                "kind": m.kind,
                "body": m.body,
                "status": m.status,
                "detail": m.detail if m.status != "sent" else None,
                "created_at": m.created_at.isoformat(),
            }
            for m in recent
        ],
    }



# Replies people send to the texts: these words stop texts from the app, or start them again.
STOP_WORDS = {"STOP", "STOPALL", "UNSUBSCRIBE", "CANCEL", "END", "QUIT", "ACHA"}
START_WORDS = {"START", "UNSTOP", "ANZA"}


def handle_reply(sender_number, body):
    """A reply to one of the app's texts. STOP (or ACHA) opts that number out for every company that
    texts it, since they all send from the same number; START (or ANZA) opts it back in. Anything
    else is ignored. Returns how many customers changed."""
    word = (body or "").strip().upper().rstrip(".!")
    if word in STOP_WORDS:
        opt_out = True
    elif word in START_WORDS:
        opt_out = False
    else:
        return 0
    number = phone_number(sender_number if str(sender_number).startswith(("+", "0")) else f"+{sender_number}", None)
    if not number:
        return 0
    changed = 0
    # Few customers share a number's last three digits, so only those are read and compared.
    candidates = Customer.query.filter(Customer.phone.like(f"%{number[-3:]}"), Customer.sms_opt_out.is_(not opt_out))
    for customer in candidates:
        company = db.session.get(Company, customer.company_id)
        if company and phone_number(customer.phone, company.currency) == number:
            customer.sms_opt_out = opt_out
            changed += 1
    db.session.commit()
    current_app.logger.info("Text reply %s: %s customer(s) %s", word, changed, "opted out" if opt_out else "opted back in")
    return changed
