"""Managing API keys and webhooks (owners), technicians' calendar links, and the calendar feed itself."""
import secrets

from flask import Blueprint, Response, jsonify

from app import db
from app.models.integrations import ApiKey, WebhookDelivery, WebhookEndpoint
from app.services import audit
from app.services.billing import require_feature
from app.services.email import app_link
from app.services.integrations import EVENTS, SCOPES, calendar_feed, calendar_user, new_api_key, new_calendar_token, public_address
from app.utils.auth import current_user, roles
from app.utils.time import utcnow
from app.utils.validation import ValidationError, json_body, text
from app.i18n import _

bp = Blueprint("integrations", __name__)
feed_bp = Blueprint("calendar_feed", __name__)
MAX_KEYS = 20
MAX_ENDPOINTS = 10


def key_out(key):
    return {
        "id": key.id,
        "name": key.name,
        "prefix": key.prefix,
        "scopes": key.scopes or [],
        "created_at": key.created_at.isoformat(),
        "last_used_at": key.last_used_at.isoformat() if key.last_used_at else None,
        "revoked": key.revoked_at is not None,
    }


def endpoint_out(endpoint):
    recent = WebhookDelivery.query.filter_by(endpoint_id=endpoint.id).order_by(WebhookDelivery.id.desc()).limit(10).all()
    return {
        "id": endpoint.id,
        "url": endpoint.url,
        "events": endpoint.events or [],
        "active": endpoint.active,
        "recent": [
            {"id": d.id, "event": d.event, "status": d.status, "attempts": d.attempts, "last_status_code": d.last_status_code, "last_error": d.last_error, "created_at": d.created_at.isoformat()}
            for d in recent
        ],
    }


def everything(company_id):
    keys = ApiKey.query.filter_by(company_id=company_id).order_by(ApiKey.id.desc()).all()
    endpoints = WebhookEndpoint.query.filter_by(company_id=company_id).order_by(WebhookEndpoint.id).all()
    return {"keys": [key_out(k) for k in keys], "webhooks": [endpoint_out(e) for e in endpoints], "scopes": list(SCOPES), "events": list(EVENTS), "api_base": app_link("/api/v1")}


def read_list(data, key, allowed, label):
    value = data.get(key)
    if not isinstance(value, list) or not value or any(item not in allowed for item in value):
        raise ValidationError(_("Choose at least one of: {options}", options=", ".join(allowed)) if label else _("Send the request as JSON."))
    return list(dict.fromkeys(value))


@bp.get("")
@roles("boss")
def overview():
    user = current_user()
    require_feature(user.company_id, "api")
    return jsonify(**everything(user.company_id))


@bp.post("/keys")
@roles("boss")
def add_key():
    """The key is in this answer only: it's stored as a hash."""
    user = current_user()
    require_feature(user.company_id, "api")
    data = json_body()
    name = text(data, "name", "Name", required=True, max_length=80)
    scopes = read_list(data, "scopes", SCOPES, "Scopes")
    if ApiKey.query.filter_by(company_id=user.company_id, revoked_at=None).count() >= MAX_KEYS:
        raise ValidationError(_("A company can have at most {count} API keys", count=MAX_KEYS))
    key, prefix, key_hash = new_api_key()
    db.session.add(ApiKey(company_id=user.company_id, name=name, prefix=prefix, key_hash=key_hash, scopes=scopes, created_by=user.id))
    audit.record("api_key_created", user=user, detail=f"{name} (mp_{prefix}_…)")
    db.session.commit()
    return jsonify(key=key, **everything(user.company_id)), 201


@bp.post("/keys/<int:kid>/revoke")
@roles("boss")
def revoke_key(kid):
    user = current_user()
    require_feature(user.company_id, "api")
    key = ApiKey.query.filter_by(id=kid, company_id=user.company_id).first_or_404()
    if not key.revoked_at:
        key.revoked_at = utcnow()
        audit.record("api_key_revoked", user=user, detail=f"{key.name} (mp_{key.prefix}_…)")
    db.session.commit()
    return jsonify(**everything(user.company_id))


@bp.post("/webhooks")
@roles("boss")
def add_webhook():
    """The signing secret is in this answer only."""
    user = current_user()
    require_feature(user.company_id, "api")
    data = json_body()
    url = text(data, "url", "Address", required=True, max_length=500)
    public_address(url)
    events = read_list(data, "events", EVENTS, "Events")
    if WebhookEndpoint.query.filter_by(company_id=user.company_id).count() >= MAX_ENDPOINTS:
        raise ValidationError(_("A company can have at most {count} webhooks", count=MAX_ENDPOINTS))
    secret = "whsec_" + secrets.token_urlsafe(32)
    db.session.add(WebhookEndpoint(company_id=user.company_id, url=url, secret=secret, events=events))
    audit.record("webhook_created", user=user, detail=url)
    db.session.commit()
    return jsonify(secret=secret, **everything(user.company_id)), 201


@bp.patch("/webhooks/<int:wid>")
@roles("boss")
def update_webhook(wid):
    user = current_user()
    require_feature(user.company_id, "api")
    endpoint = WebhookEndpoint.query.filter_by(id=wid, company_id=user.company_id).first_or_404()
    data = json_body()
    if "events" in data:
        endpoint.events = read_list(data, "events", EVENTS, "Events")
    if "active" in data:
        if not isinstance(data["active"], bool):
            raise ValidationError(_("{label} must be one of: {options}", label=_("Active"), options="true, false"))
        endpoint.active = data["active"]
    db.session.commit()
    return jsonify(**everything(user.company_id))


@bp.delete("/webhooks/<int:wid>")
@roles("boss")
def delete_webhook(wid):
    user = current_user()
    endpoint = WebhookEndpoint.query.filter_by(id=wid, company_id=user.company_id).first_or_404()
    WebhookDelivery.query.filter_by(endpoint_id=endpoint.id).delete()
    audit.record("webhook_deleted", user=user, detail=endpoint.url)
    db.session.delete(endpoint)
    db.session.commit()
    return jsonify(**everything(user.company_id))


@bp.post("/calendar")
@roles("mechanic")
def calendar_link():
    """A technician's private calendar link (a new one ends the old). Shown in this answer only."""
    user = current_user()
    require_feature(user.company_id, "api")
    token = new_calendar_token(user)
    db.session.commit()
    return jsonify(url=app_link(f"/api/calendar/{token}.ics"))


@bp.delete("/calendar")
@roles("mechanic")
def end_calendar_link():
    user = current_user()
    user.calendar_token_hash = None
    db.session.commit()
    return jsonify(ok=True)


@feed_bp.get("/<token>.ics")
def feed(token):
    """No sign-in: the link is the key. Unknown links get a 404 (and calendar apps stop asking)."""
    from app.services.billing import has_feature

    user = calendar_user(token)
    if not user or not has_feature(user.company_id, "api"):
        return Response("Not found", status=404, mimetype="text/plain")
    return Response(calendar_feed(user), mimetype="text/calendar", headers={"Cache-Control": "private, max-age=300"})
