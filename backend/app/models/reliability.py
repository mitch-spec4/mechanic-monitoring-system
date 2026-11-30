from app import db
from app.utils.time import utcnow


class FailureCode(db.Model):
    """A company's list of what went wrong (problem), why (cause) and what was done (action),
    picked on a job's worksheet. Starts from a starter list the company can edit."""

    __table_args__ = (db.UniqueConstraint("company_id", "kind", "label", name="uq_failure_code_company_kind_label"),)

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    kind = db.Column(db.String(10), nullable=False)  # problem, cause, action
    label = db.Column(db.String(120), nullable=False)
    active = db.Column(db.Boolean, nullable=False, default=True, server_default="1")
    position = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class Downtime(db.Model):
    """When a piece of equipment went down and came back up (ended_at empty while it's down),
    usually linked to the job that fixed it."""

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    machine_id = db.Column(db.Integer, db.ForeignKey("machine.id"), nullable=False, index=True)
    job_id = db.Column(db.Integer, db.ForeignKey("job.id"), nullable=True, index=True)
    started_at = db.Column(db.DateTime, nullable=False, index=True)
    ended_at = db.Column(db.DateTime, index=True)
    note = db.Column(db.String(300))
    recorded_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    ended_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
