from app import db
from app.utils.time import utcnow


class ApiKey(db.Model):
    """A company's key for the public API. Only its hash is kept; `prefix` identifies it on screen."""

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    name = db.Column(db.String(80), nullable=False)
    prefix = db.Column(db.String(16), nullable=False)
    key_hash = db.Column(db.String(64), nullable=False, unique=True)
    scopes = db.Column(db.JSON, nullable=False, default=list)
    created_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    last_used_at = db.Column(db.DateTime)
    revoked_at = db.Column(db.DateTime)


class WebhookEndpoint(db.Model):
    """Where a company wants to hear about events, signed with its secret."""

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    url = db.Column(db.String(500), nullable=False)
    # The signing secret: shown once when made; kept to sign each delivery.
    secret = db.Column(db.String(80), nullable=False)
    events = db.Column(db.JSON, nullable=False, default=list)
    active = db.Column(db.Boolean, nullable=False, default=True, server_default="1")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class WebhookDelivery(db.Model):
    """One event for one endpoint: tried at once, then again with longer waits until delivered or given up."""

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    endpoint_id = db.Column(db.Integer, db.ForeignKey("webhook_endpoint.id"), nullable=False, index=True)
    event = db.Column(db.String(40), nullable=False)
    payload = db.Column(db.JSON, nullable=False)
    status = db.Column(db.String(10), nullable=False, default="pending", index=True)  # pending, delivered, failed
    attempts = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    next_attempt_at = db.Column(db.DateTime, index=True)
    last_status_code = db.Column(db.Integer)
    last_error = db.Column(db.String(300))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    delivered_at = db.Column(db.DateTime)
