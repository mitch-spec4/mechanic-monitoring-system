from app.utils.time import utcnow

from app import db


class Review(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False, index=True)
    mechanic_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    machine_id = db.Column(db.Integer, db.ForeignKey("machine.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    service_record_id = db.Column(db.Integer, db.ForeignKey("service_record.id"), nullable=False, unique=True)
    rating = db.Column(db.Integer, nullable=False)
    comment = db.Column(db.Text)
    advice = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class FeedbackRequest(db.Model):
    """"How did we do?": emailed to the customer after a job is completed, with a one-time link to a
    page where they rate the work without signing in. Only the link's hash is stored."""

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    job_id = db.Column(db.Integer, db.ForeignKey("job.id"), nullable=False, unique=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False, index=True)
    service_record_id = db.Column(db.Integer, db.ForeignKey("service_record.id"), nullable=False)
    email = db.Column(db.String(150), nullable=False)
    token_hash = db.Column(db.String(64), unique=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    # Sent by the daily run once this time has passed (at once when the company's delay is 0 days).
    send_after = db.Column(db.DateTime, nullable=False, index=True)
    sent_at = db.Column(db.DateTime)
    expires_at = db.Column(db.DateTime)
    answered_at = db.Column(db.DateTime)
    review_id = db.Column(db.Integer, db.ForeignKey("review.id"), nullable=True)
