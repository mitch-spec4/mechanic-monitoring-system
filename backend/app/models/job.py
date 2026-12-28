from app.utils.time import utcnow

from app import db
from app.models.constants import DEFAULT_PRIORITY


class Job(db.Model):
    # The job lists: one company's jobs, newest first, without reading every other company's.
    __table_args__ = (db.Index("ix_job_company_id_id", "company_id", "id"),)

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False)
    priority = db.Column(db.String(30), nullable=False, default=DEFAULT_PRIORITY)
    status = db.Column(db.String(40), nullable=False, default="Pending")
    job_type = db.Column(db.String(80))
    location = db.Column(db.String(200))
    due_date = db.Column(db.Date)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=True, index=True)
    machine_id = db.Column(db.Integer, db.ForeignKey("machine.id"), nullable=True, index=True)
    mechanic_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    # A visit booked by a customer for their service request: an inspection or the repair after
    # it, at a time they picked. The technician taps "On my way" before leaving for it; customers
    # get a reminder the day before (reminder_sent_at).
    request_id = db.Column(db.Integer, db.ForeignKey("service_request.id"), nullable=True, index=True)
    visit = db.Column(db.String(20))
    scheduled_start = db.Column(db.DateTime, index=True)
    scheduled_end = db.Column(db.DateTime)
    on_the_way_at = db.Column(db.DateTime)
    # When the technician said they had reached the site (travel time is the gap from on_the_way_at).
    arrived_at = db.Column(db.DateTime)
    reminder_sent_at = db.Column(db.DateTime)
    # Made by a maintenance plan: completing it moves the plan's next due date on.
    plan_id = db.Column(db.Integer, db.ForeignKey("maintenance_plan.id"), nullable=True, index=True)
    # Made from a service in the catalog, and how long the work should take (from the service).
    service_id = db.Column(db.Integer, db.ForeignKey("service_template.id"), nullable=True, index=True)
    estimated_minutes = db.Column(db.Integer)
    # Its place in its technician's planned route for route_date (app/services/routing.py). Where
    # it is comes from its equipment's site.
    route_date = db.Column(db.Date)
    route_order = db.Column(db.Integer)
    # What the customer is charged, in cents (job costing; managers only).
    charged_cents = db.Column(db.Integer)
    # Customer sign-off at completion: a signature (stored as a JobFile of kind "signature")
    # with the signer's name, or the reason nobody could sign.
    signed_by_name = db.Column(db.String(120))
    signed_at = db.Column(db.DateTime)
    no_signature_reason = db.Column(db.Text)
    # What went wrong, why, and what was done (the company's failure codes), from the worksheet.
    failure_problem_id = db.Column(db.Integer, db.ForeignKey("failure_code.id"), nullable=True)
    failure_cause_id = db.Column(db.Integer, db.ForeignKey("failure_code.id"), nullable=True)
    failure_action_id = db.Column(db.Integer, db.ForeignKey("failure_code.id"), nullable=True)
    # Custom fields' values ({field id: value}) and the company's own status name, if one is set
    # (it always maps onto `status`, and is cleared when `status` changes).
    custom = db.Column(db.JSON, nullable=False, default=dict, server_default="{}")
    custom_status_id = db.Column(db.Integer, db.ForeignKey("custom_status.id"), nullable=True)
    # Branches: the branch it belongs to (empty: the default branch).
    branch_id = db.Column(db.Integer, db.ForeignKey("branch.id"), nullable=True, index=True)
