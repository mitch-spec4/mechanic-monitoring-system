from app import db
from app.utils.time import utcnow


class JobCrewMember(db.Model):
    """A technician working on a job alongside its lead (Job.mechanic_id). Each clocks their own time."""

    __table_args__ = (db.UniqueConstraint("job_id", "user_id", name="uq_job_crew_member"),)

    id = db.Column(db.Integer, primary_key=True)
    job_id = db.Column(db.Integer, db.ForeignKey("job.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    added_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    added_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class EquipmentNote(db.Model):
    """A staff-only note on a piece of equipment. Customers never see these; never deleted."""

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    machine_id = db.Column(db.Integer, db.ForeignKey("machine.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
