"""Calendar feeds, API keys and webhooks (Business plan).

Calendar: each technician can make a private link to an iCalendar feed of their unfinished jobs
(booked visits at their time, other jobs on their due date, all day), for Google, Outlook or Apple
Calendar. Only the link token's hash is stored; making a new link ends the old one.

API keys: "mp_<prefix>_<secret>", shown once; only the hash is stored. Each has scopes, is used as
"Authorization: Bearer <key>" on /api/v1, can be revoked, and is limited per minute.

Webhooks: a company's https endpoints get job and request events as JSON, signed:
X-MechanicPro-Timestamp and X-MechanicPro-Signature: sha256=HMAC_SHA256(secret, "<timestamp>.<body>").
Each delivery is tried at once, then after 1, 5, 30, 120 and 720 minutes, and given up after that.
URLs that resolve to private or local addresses are refused, when saved and again each time one is
sent; the connection goes to the very addresses just checked (no second DNS lookup that could answer
differently), and redirects aren't followed, since they could point anywhere.
"""
import hashlib
import hmac
import http.client
import ipaddress
import json
import secrets
import socket
import ssl
import time
import urllib.parse
from datetime import timedelta

from flask import after_this_request, current_app, has_request_context, request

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


def public_ip(ip):
    """On the public internet: not private, local, link-local, shared (100.64/10), reserved or multicast."""
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified)


def resolve(host, port):
    """The host's addresses (as getaddrinfo gives them), refused if any of them isn't public."""
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise ValidationError(_("That address can't be found.")) from None
    if not found or not all(public_ip(ipaddress.ip_address(info[4][0].split("%")[0])) for info in found):
        raise ValidationError(_("A webhook address must be on the public internet."))
    return found


def public_address(url):
    """Refuse a URL that isn't https, or whose host resolves to a private, local or reserved address.
    Returns the checked addresses to connect to (None where private ones are allowed, in development)."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise ValidationError(_("A webhook address must start with https://"))
    try:
        port = parts.port or 443
    except ValueError:
        raise ValidationError(_("That address can't be found.")) from None
    if current_app.config.get("WEBHOOKS_ALLOW_PRIVATE"):
        return None
    return resolve(parts.hostname, port)


class PinnedConnection(http.client.HTTPSConnection):
    """HTTPS to addresses that were checked a moment ago, with the certificate checked against the host
    name as usual: there's no second DNS lookup between the check and the connection."""

    def __init__(self, host, port, addresses, timeout):
        self.tls = ssl.create_default_context()
        super().__init__(host, port, timeout=timeout, context=self.tls)
        self.addresses = addresses

    def connect(self):
        problem = None
        for family, kind, proto, _canonical, address in self.addresses:
            sock = None
            try:
                sock = socket.socket(family, kind, proto)
                sock.settimeout(self.timeout)
                sock.connect(address)
                self.sock = self.tls.wrap_socket(sock, server_hostname=self.host)
                return
            except OSError as error:
                if sock is not None:
                    sock.close()
                problem = error
        raise problem or OSError("No address to connect to")


def post(url, body, headers):
    """One POST to a webhook address, checked again as it's sent. Redirects aren't followed: the status
    code is returned as it is."""
    parts = urllib.parse.urlsplit(url)
    addresses = public_address(url)
    port = parts.port or 443
    if addresses is None:
        connection = http.client.HTTPSConnection(parts.hostname, port, timeout=TIMEOUT_SECONDS)
    else:
        connection = PinnedConnection(parts.hostname, port, addresses, TIMEOUT_SECONDS)
    target = urllib.parse.quote(parts.path or "/", safe="/%:@!$&'()*+,;=~")
    if parts.query:
        target += "?" + urllib.parse.quote(parts.query, safe="/%:@!$&'()*+,;=~?")
    try:
        connection.request("POST", target, body=body, headers=headers)
        return connection.getresponse().status
    finally:
        connection.close()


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
    """Queue an event for the company's endpoints that want it (nothing without the plan). It's sent once
    the answer to this request has gone, so nobody waits on an endpoint; the cron route and the daily run
    send the retries, and anything that couldn't go then."""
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
    if queued:
        db.session.flush()
        if current_app.config.get("WEBHOOKS_INLINE"):
            for delivery in queued:
                attempt(delivery)
        else:
            send_after_response([delivery.id for delivery in queued])
    return queued


def send_after_response(ids):
    """Send these new deliveries once the response has gone (WEBHOOKS_AFTER_RESPONSE). Outside a
    request (a command), they wait for the cron route."""
    if not current_app.config.get("WEBHOOKS_AFTER_RESPONSE") or not has_request_context():
        return
    # Kept with this request (not on g, which a request can share with its app context).
    waiting = request.environ.get("mechanicpro.webhooks")
    if waiting is None:
        waiting = request.environ["mechanicpro.webhooks"] = []
        app = current_app._get_current_object()

        @after_this_request
        def when_sent(response):
            response.call_on_close(lambda: send_waiting(app, waiting))
            return response

    waiting.extend(ids)


def send_waiting(app, ids):
    """After a response: its new deliveries, unless they were rolled back or something has tried them."""
    with app.app_context():
        try:
            new = (
                WebhookDelivery.query.join(WebhookEndpoint, WebhookEndpoint.id == WebhookDelivery.endpoint_id)
                .filter(WebhookDelivery.id.in_(ids), WebhookDelivery.status == "pending", WebhookDelivery.attempts == 0, WebhookEndpoint.active.is_(True))
                .order_by(WebhookDelivery.id)
                .all()
            )
            deliver(new, app.config.get("WEBHOOKS_TIME_BUDGET", 50))
        except Exception:  # noqa: BLE001 (the cron route tries them again)
            db.session.rollback()
            app.logger.exception("Sending webhooks after a response failed")


def sign(secret, timestamp, body):
    return "sha256=" + hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()


def attempt(delivery, now=None):
    """One try. Success is a 2xx answer in time; anything else (a redirect too) is tried again later."""
    now = now or utcnow()
    endpoint = db.session.get(WebhookEndpoint, delivery.endpoint_id)
    body = json.dumps(delivery.payload, separators=(",", ":"), default=str).encode()
    timestamp = str(int(time.time()))
    delivery.attempts += 1
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "MechanicPro-Webhooks/1",
        "X-MechanicPro-Event": delivery.event,
        "X-MechanicPro-Delivery": str(delivery.id),
        "X-MechanicPro-Timestamp": timestamp,
        "X-MechanicPro-Signature": sign(endpoint.secret, timestamp, body),
    }
    try:
        status = post(endpoint.url, body, headers)
    except (OSError, http.client.HTTPException, ValidationError, ValueError) as problem:
        delivery.last_status_code = None
        delivery.last_error = (str(getattr(problem, "message", None) or problem) or type(problem).__name__)[:300]
    else:
        delivery.last_status_code = status
        if 200 <= status < 300:
            delivery.status, delivery.delivered_at, delivery.last_error, delivery.next_attempt_at = "delivered", now, None, None
            return True
        delivery.last_error = f"HTTP {status}"
    if delivery.attempts > len(RETRY_MINUTES):
        delivery.status, delivery.next_attempt_at = "failed", None
    else:
        delivery.next_attempt_at = now + timedelta(minutes=RETRY_MINUTES[delivery.attempts - 1])
    return False


def deliver(deliveries, budget, now=None):
    """Try each delivery once, saving each try as it's made. An endpoint that fails isn't tried again in
    the same run, and no new try starts after `budget` seconds, so a slow endpoint can't hold the rest
    up or outlast the web worker: whatever's left goes next run."""
    started = time.monotonic()
    tried = delivered = 0
    failing = set()
    for delivery in deliveries:
        if delivery.endpoint_id in failing:
            continue
        tried += 1
        if attempt(delivery, now):
            delivered += 1
        else:
            failing.add(delivery.endpoint_id)
        db.session.commit()
        if time.monotonic() - started >= budget:
            break
    return {"webhook_deliveries": tried, "delivered": delivered}


def deliver_due(now=None, limit=200):
    """Deliveries whose time has come, to endpoints that are switched on (the cron route and the daily
    run), within WEBHOOKS_TIME_BUDGET seconds."""
    now = now or utcnow()
    due = (
        WebhookDelivery.query.join(WebhookEndpoint, WebhookEndpoint.id == WebhookDelivery.endpoint_id)
        .filter(WebhookDelivery.status == "pending", WebhookDelivery.next_attempt_at <= now, WebhookEndpoint.active.is_(True))
        .order_by(WebhookDelivery.next_attempt_at, WebhookDelivery.id)
        .limit(limit)
        .all()
    )
    return deliver(due, current_app.config.get("WEBHOOKS_TIME_BUDGET", 50), now)

