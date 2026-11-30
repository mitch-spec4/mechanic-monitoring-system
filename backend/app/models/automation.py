from app import db
from app.utils.time import utcnow


class AutomationRule(db.Model):
    """"When this happens, do that": a trigger and an action from fixed lists, with optional
    conditions. Ready-made rules (`preset`) are added switched off, once per company."""

    __table_args__ = (db.UniqueConstraint("company_id", "preset", name="uq_automation_rule_company_preset"),)

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    trigger = db.Column(db.String(30), nullable=False, index=True)
    # {job_type, equipment_type, priority, customer_id}: every one given must match.
    conditions = db.Column(db.JSON, nullable=False, default=dict)
    action = db.Column(db.String(30), nullable=False)
    # What the action needs: {to, message} for emails, {role, message} for notifications,
    # {mechanic_id} to assign, {status} to change the status.
    params = db.Column(db.JSON, nullable=False, default=dict)
    enabled = db.Column(db.Boolean, nullable=False, default=False, server_default="0")
    preset = db.Column(db.String(40))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class AutomationRun(db.Model):
    """Every time a rule ran (or was held back), with what happened."""

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    rule_id = db.Column(db.Integer, db.ForeignKey("automation_rule.id"), nullable=True, index=True)
    trigger = db.Column(db.String(30), nullable=False)
    job_id = db.Column(db.Integer, db.ForeignKey("job.id"), nullable=True, index=True)
    request_id = db.Column(db.Integer, db.ForeignKey("service_request.id"), nullable=True)
    outcome = db.Column(db.String(10), nullable=False)  # done, skipped, failed
    detail = db.Column(db.String(300))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
