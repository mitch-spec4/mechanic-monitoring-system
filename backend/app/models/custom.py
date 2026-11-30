from app import db
from app.utils.time import utcnow


class CustomField(db.Model):
    """A field a company adds to its jobs, equipment or customers. Values live in each record's
    `custom` column, keyed by the field's ID; customers only see fields marked customer_visible."""

    __table_args__ = (db.UniqueConstraint("company_id", "entity", "label", name="uq_custom_field_company_entity_label"),)

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    entity = db.Column(db.String(12), nullable=False)  # job, equipment, customer
    label = db.Column(db.String(80), nullable=False)
    kind = db.Column(db.String(10), nullable=False)  # text, number, date, choice
    options = db.Column(db.JSON, nullable=False, default=list)
    customer_visible = db.Column(db.Boolean, nullable=False, default=False, server_default="0")
    active = db.Column(db.Boolean, nullable=False, default=True, server_default="1")
    position = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class CustomStatus(db.Model):
    """A company's own name for a stage of a job ("Waiting for parts"), mapped onto one of the core
    statuses (Paused), which the state machine and reports keep using."""

    __table_args__ = (db.UniqueConstraint("company_id", "name", name="uq_custom_status_company_name"),)

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    name = db.Column(db.String(60), nullable=False)
    core_status = db.Column(db.String(40), nullable=False)
    active = db.Column(db.Boolean, nullable=False, default=True, server_default="1")
    position = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
