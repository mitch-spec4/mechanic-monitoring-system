"""Job alerts on a technician's phone, also with the app closed (Web Push).

- A technician turns them on per phone. The phone's browser gives an address at its maker's push service and
  two keys; the alert is encrypted with those, so the push service can't read it.
- The site's own key comes from SECRET_KEY, like the two-step sign-in keys: nothing to set up. Changing
  SECRET_KEY means turning alerts on again.
- Sent once the answer has gone, so nobody waits for it, and only if the change was saved. An alert that
  can't be sent isn't tried again: the notification is still in the app.
"""
import base64
import hashlib
import http.client
import json
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

import http_ece
import jwt
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from flask import after_this_request, current_app, has_request_context, request
from sqlalchemy import inspect

from app import db
from app.i18n import _
from app.models.notification import Notification, PushSubscription
from app.models.user import User
from app.utils.validation import ValidationError

# Chrome and Samsung, Chrome Beta, Firefox, Safari, Edge. The server posts to the address a phone gives, so
# nowhere else.
SERVICES = ("fcm.googleapis.com", "jmt17.google.com", "push.services.mozilla.com", "push.apple.com", "notify.windows.com")
CURVE = ec.SECP256R1()
CURVE_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
PHONES_EACH = 5
KEEP_SECONDS = 24 * 3600  # how long the push service holds an alert for a phone that's off


def _encode(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _site_key():
    seed = hashlib.sha512(f"push:{current_app.config['SECRET_KEY']}".encode()).digest()
    return ec.derive_private_key(int.from_bytes(seed, "big") % (CURVE_ORDER - 1) + 1, CURVE)


def public_key(key=None):
    return _encode((key or _site_key()).public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))


def remember(user, data):
    """Alerts on this phone go to this person from now on. The caller commits."""
    try:
        endpoint, p256dh, auth = data["endpoint"], data["keys"]["p256dh"], data["keys"]["auth"]
        address = urlsplit(endpoint)
        known = any(f".{address.netloc}".endswith(f".{service}") for service in SERVICES)
        ec.EllipticCurvePublicKey.from_encoded_point(CURVE, _decode(p256dh))
        if address.scheme != "https" or not known or len(endpoint) > 1000 or len(_decode(auth)) != 16:
            raise ValueError
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ValidationError(_("Job alerts don't work in this browser.")) from None
    phone = PushSubscription.query.filter_by(endpoint=endpoint).first() or PushSubscription(endpoint=endpoint)
    phone.user_id, phone.p256dh, phone.auth, phone.token_version = user.id, p256dh, auth, user.token_version
    db.session.add(phone)
    for old in PushSubscription.query.filter_by(user_id=user.id).order_by(PushSubscription.id.desc()).offset(PHONES_EACH):
        db.session.delete(old)


def after_response(notification):
    if not has_request_context():
        return
    waiting = request.environ.get("mechanicpro.push")
    if waiting is None:
        waiting = request.environ["mechanicpro.push"] = []
        app = current_app._get_current_object()

        @after_this_request
        def when_sent(response):
            ids = [item.identity[0] for item in map(inspect, waiting) if item.persistent]
            response.call_on_close(lambda: send(app, ids))
            return response

    waiting.append(notification)


def send(app, ids):
    """These notifications, to the phones of the people they're for (not after a password change or removal)."""
    with app.app_context():
        try:
            found = (
                db.session.query(Notification, PushSubscription)
                .join(PushSubscription, PushSubscription.user_id == Notification.user_id)
                .join(User, User.id == Notification.user_id)
                .filter(Notification.id.in_(ids), User.removed_at.is_(None), User.token_version == PushSubscription.token_version)
                .all()
            )
            key = _site_key() if found else None
            for notification, phone in found:
                if post(key, phone, {"title": notification.title, "body": notification.message}) in (404, 410):
                    db.session.delete(phone)  # turned off, signed out or uninstalled
            db.session.commit()
        except Exception:  # noqa: BLE001 (the notification is in the app either way)
            db.session.rollback()
            app.logger.exception("Sending job alerts failed")


def post(key, phone, alert):
    """The push service's answer (201 is good), or None when it couldn't be reached."""
    host = urlsplit(phone.endpoint).netloc
    claims = {"aud": f"https://{host}", "exp": int(time.time()) + 3600, "sub": current_app.config.get("APP_URL") or "https://mechanicpro.app"}
    headers = {
        "Authorization": f"vapid t={jwt.encode(claims, key, algorithm='ES256')}, k={public_key(key)}",
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        "TTL": str(KEEP_SECONDS),
        "Urgency": "high",
    }
    try:
        body = http_ece.encrypt(
            json.dumps(alert).encode(), private_key=ec.generate_private_key(CURVE), dh=_decode(phone.p256dh), auth_secret=_decode(phone.auth), version="aes128gcm"
        )
        with urllib.request.urlopen(urllib.request.Request(phone.endpoint, body, headers), timeout=5) as answer:  # noqa: S310 (SERVICES, https)
            return answer.status
    except urllib.error.HTTPError as problem:
        status = problem.code
    except (OSError, http.client.HTTPException, ValueError):
        status = None
    if status not in (404, 410):
        current_app.logger.warning("A job alert wasn't accepted by %s (%s)", host, status or "no answer")
    return status
