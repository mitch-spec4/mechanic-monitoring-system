from app import db
from app.utils.time import utcnow


class TimeOff(db.Model):
    """Days a technician is away (leave, training, sick). Suggestions rank them last for those days
    and assigning them a job on one shows a warning."""

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    start_on = db.Column(db.Date, nullable=False)
    end_on = db.Column(db.Date, nullable=False)
    reason = db.Column(db.String(120))
    created_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
