from app import db
from app.utils.time import utcnow


class SmsMessage(db.Model):
    """Every text message the app sent, or held back (opted out, no number, over the month's cap),
    so the monthly count and the manager's usage list come from one place."""

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=True, index=True)
    to = db.Column(db.String(20))
    kind = db.Column(db.String(20), nullable=False)  # reminder, on_the_way, service_due
    body = db.Column(db.String(480), nullable=False)
    status = db.Column(db.String(10), nullable=False)  # sent, skipped, failed
    detail = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
