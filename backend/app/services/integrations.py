"""Calendar feeds, API keys and webhooks (Business plan).

Calendar: each technician can make a private link to an iCalendar feed of their unfinished jobs
(booked visits at their time, other jobs on their due date, all day), for Google, Outlook or Apple
Calendar. Only the link token's hash is stored; making a new link ends the old one.

API keys: "mp_<prefix>_<secret>", shown once; only the hash is stored. Each has scopes, is used as
"Authorization: Bearer <key>" on /api/v1, can be revoked, and is limited per minute.

Webhooks: a company's https endpoints get job and request events as JSON, signed:
X-MechanicPro-Timestamp and X-MechanicPro-Signature: sha256=HMAC_SHA256(secret, "<timestamp>.<body>").
Each delivery is tried at once, then after 1, 5, 30, 120 and 720 minutes, and given up after that.
URLs that resolve to private or local addresses are refused (when saved and when sent).
"""
import hashlib
import hmac
import ipaddress
import json
import secrets
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta

from flask import current_app

from app import db
from app.models.company import Company
from app.models.integrations import ApiKey, WebhookDelivery, WebhookEndpoint
from app.models.job import Job
from app.models.user import User
from app.services.billing import has_feature
from app.utils.time import utcnow
from app.utils.validation import ValidationError
from app.i18n import _

SCOPES = ("jobs:read", "jobs:write", "equipment:read", "customers:read", "requests:read")
EVENTS = ("job.created", "job.assigned", "job.status_changed", "job.completed", "request.created")
RETRY_MINUTES = (1, 5, 30, 120, 720)
TIMEOUT_SECONDS = 8


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


# ---------- API keys ----------


def new_api_key():
    """(key, prefix, hash): the key is shown once."""
    prefix = secrets.token_hex(4)
    key = f"mp_{prefix}_{secrets.token_urlsafe(32)}"
    return key, prefix, digest(key)


def key_from_header(header):
    """The active key a request's "Authorization: Bearer mp_..." names, or None."""
    if not header or not header.startswith("Bearer mp_"):
        return None
    key = ApiKey.query.filter_by(key_hash=digest(header[len("Bearer ") :].strip())).first()
    if not key or key.revoked_at:
        return None
    return key


# ---------- Calendar ----------


def new_calendar_token(user):
    token = secrets.token_urlsafe(32)
    user.calendar_token_hash = digest(token)
    return token


def calendar_user(token):
    if not token or len(token) > 100:
        return None
    return User.query.filter_by(calendar_token_hash=digest(token), role="mechanic", removed_at=None).first()


def ics_text(value):
    """RFC 5545 text: backslash, semicolon, comma and newlines escaped."""
    return (value or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n")


def fold(line):
    """Lines of at most 75 octets, continued with a space."""
    raw = line.encode()
    if len(raw) <= 75:
        return line
    parts, start = [], 0
    while start < len(raw):
        size = 75 if start == 0 else 74
        end = min(start + size, len(raw))
        # Don't cut a character in two.
        while end < len(raw) and (raw[end] & 0xC0) == 0x80:
            end -= 1
        parts.append(raw[start:end].decode())
        start = end
    return "\r\n ".join(parts)


def stamp(moment):
    return moment.strftime("%Y%m%dT%H%M%SZ")


def calendar_feed(user, now=None):
    """An iCalendar of the technician's unfinished jobs (theirs and their crew's)."""
    from app.services.crew import technician_jobs

    now = now or utcnow()
    company = db.session.get(Company, user.company_id)
    jobs = technician_jobs(Job.query.filter(Job.company_id == user.company_id, Job.status.notin_(("Completed", "Cancelled"))), user.id).all()
    host = urllib.parse.urlparse(current_app.config.get("APP_URL") or "https://mechanicpro.app").hostname or "mechanicpro.app"
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//MechanicPro//Jobs//EN", "CALSCALE:GREGORIAN", f"X-WR-CALNAME:{ics_text(company.name)}"]
    for job in jobs:
        if job.scheduled_start:
            end = job.scheduled_end or job.scheduled_start + timedelta(hours=2)
            when = [f"DTSTART:{stamp(job.scheduled_start)}", f"DTEND:{stamp(end)}"]
        elif job.due_date:
            when = [f"DTSTART;VALUE=DATE:{job.due_date:%Y%m%d}", f"DTEND;VALUE=DATE:{job.due_date + timedelta(days=1):%Y%m%d}"]
        else:
            continue
        lines += [
            "BEGIN:VEVENT",
            f"UID:job-{job.id}@{host}",
            f"DTSTAMP:{stamp(now)}",
            *when,
            f"SUMMARY:{ics_text(job.title)}",
            f"DESCRIPTION:{ics_text(job.description)}",
            *([f"LOCATION:{ics_text(job.location)}"] if job.location else []),
            f"STATUS:{'CONFIRMED' if job.status != 'Pending' else 'TENTATIVE'}",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(fold(line) for line in lines) + "\r\n"


# ---------- Webhooks ----------


def public_address(url):
    """Refuse a URL that isn't https, or whose host resolves to a private, local or reserved address."""
    parts = urllib.parse.urlparse(url)
    if parts.scheme != "https" or not parts.hostname:
        raise ValidationError(_("A webhook address must start with https://"))
    if current_app.config.get("WEBHOOKS_ALLOW_PRIVATE"):
        return
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(parts.hostname, parts.port or 443)}
    except socket.gaierror:
        raise ValidationError(_("That address can't be found.")) from None
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            raise ValidationError(_("A webhook address must be on the public internet."))


def job_payload(job):
    return {
        "id": job.id,
        "title": job.title,
        "status": job.status,
        "priority": job.priority,
        "job_type": job.job_type,
        "due_date": job.due_date.isoformat() if job.due_date else None,
        "customer_id": job.customer_id,
        "equipment_id": job.machine_id,
        "technician_id": job.mechanic_id,
        "scheduled_start": job.scheduled_start.isoformat() if job.scheduled_start else None,
    }


def emit(event, company_id, data):
    """Queue an event for the company's endpoints that want it (nothing without the plan)."""
    if not has_feature(company_id, "api"):
        return []
    endpoints = WebhookEndpoint.query.filter_by(company_id=company_id, active=True).all()
    queued = []
    for endpoint in endpoints:
        if event not in (endpoint.events or []):
            continue
        delivery = WebhookDelivery(
            company_id=company_id,
            endpoint_id=endpoint.id,
            event=event,
            payload={"event": event, "created_at": utcnow().isoformat() + "Z", "data": data},
            next_attempt_at=utcnow(),
        )
        db.session.add(delivery)
        queued.append(delivery)
    if queued and current_app.config.get("WEBHOOKS_INLINE"):
        db.session.flush()
        for delivery in queued:
            attempt(delivery)
    return queued


def sign(secret, timestamp, body):
    return "sha256=" + hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()


def attempt(delivery, now=None):
    """One try. Success is any 2xx answer in time."""
    now = now or utcnow()
    endpoint = db.session.get(WebhookEndpoint, delivery.endpoint_id)
    body = json.dumps(delivery.payload, separators=(",", ":"), default=str).encode()
    timestamp = str(int(time.time()))
    delivery.attempts += 1
    try:
        public_address(endpoint.url)
        request = urllib.request.Request(
            endpoint.url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "User-Agent": "MechanicPro-Webhooks/1",
                "X-MechanicPro-Event": delivery.event,
                "X-MechanicPro-Delivery": str(delivery.id),
                "X-MechanicPro-Timestamp": timestamp,
                "X-MechanicPro-Signature": sign(endpoint.secret, timestamp, body),
            },
        )
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            delivery.last_status_code = response.status
        delivery.status, delivery.delivered_at, delivery.last_error = "delivered", now, None
        delivery.next_attempt_at = None
        return True
    except urllib.error.HTTPError as problem:
        delivery.last_status_code, delivery.last_error = problem.code, f"HTTP {problem.code}"
    except (urllib.error.URLError, OSError, ValidationError, ValueError) as problem:
        delivery.last_error = str(getattr(problem, "message", None) or problem)[:300]
    if delivery.attempts > len(RETRY_MINUTES):
        delivery.status, delivery.next_attempt_at = "failed", None
    else:
        delivery.next_attempt_at = now + timedelta(minutes=RETRY_MINUTES[delivery.attempts - 1])
    return False


def deliver_due(now=None, limit=200):
    """Deliveries whose time has come (the cron route and the daily run)."""
    now = now or utcnow()
    due = (
        WebhookDelivery.query.filter(WebhookDelivery.status == "pending", WebhookDelivery.next_attempt_at <= now)
        .order_by(WebhookDelivery.next_attempt_at)
        .limit(limit)
        .all()
    )
    delivered = sum(1 for delivery in due if attempt(delivery, now))
    return {"webhook_deliveries": len(due), "delivered": delivered}

