from app import db
from app.utils.time import utcnow


class TechnicianSkill(db.Model):
    """A skill or certification a technician has ("Electrical", "Gas Safe"), with the date it
    expires, if it does. An expired one no longer counts for suggestions or warnings."""

    __table_args__ = (db.UniqueConstraint("user_id", "name", name="uq_technician_skill_user_name"),)

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    name = db.Column(db.String(80), nullable=False)
    # A certificate's number or issuer, for the record.
    reference = db.Column(db.String(120))
    expires_on = db.Column(db.Date, index=True)
    # The expiry date a reminder went out for (once per date).
    reminded_for = db.Column(db.Date)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
