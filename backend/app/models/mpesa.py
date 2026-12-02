from app import db
from app.utils.time import utcnow


class MpesaSetting(db.Model):
    """A company's own Safaricom Daraja details, for customers paying its invoices by M-Pesa.
    The secrets are stored encrypted and never shown again; off until the company switches it on."""

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, unique=True)
    enabled = db.Column(db.Boolean, nullable=False, default=False, server_default="0")
    environment = db.Column(db.String(10), nullable=False, default="sandbox", server_default="sandbox")  # sandbox, production
    till_type = db.Column(db.String(10), nullable=False, default="paybill", server_default="paybill")  # paybill, till
    shortcode = db.Column(db.String(10))
    consumer_key_enc = db.Column(db.Text)
    consumer_secret_enc = db.Column(db.Text)
    passkey_enc = db.Column(db.Text)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class MpesaRequest(db.Model):
    """One "pay by M-Pesa" prompt sent to a customer's phone, and what became of it."""

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey("invoice.id"), nullable=False, index=True)
    requested_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    phone = db.Column(db.String(15), nullable=False)
    amount_cents = db.Column(db.Integer, nullable=False)
    # The callback address holds a random token; only its hash is kept.
    token_hash = db.Column(db.String(64), nullable=False, unique=True)
    merchant_request_id = db.Column(db.String(60))
    checkout_request_id = db.Column(db.String(60), unique=True)
    # pending, paid, failed, or needs_review (money may have moved but couldn't be matched safely).
    status = db.Column(db.String(12), nullable=False, default="pending", server_default="pending")
    result_desc = db.Column(db.String(200))
    # M-Pesa's own receipt number: each can be credited once, whatever happens.
    receipt = db.Column(db.String(30), unique=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    resulted_at = db.Column(db.DateTime)
