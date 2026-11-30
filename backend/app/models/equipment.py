from app.utils.time import utcnow

from app import db


class Site(db.Model):
    """A place a customer has equipment: a factory, a branch, a quarry. Jobs on its equipment go there."""

    __table_args__ = (db.UniqueConstraint("customer_id", "name", name="uq_site_customer_name"),)

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False, index=True)
    name = db.Column(db.String(150), nullable=False)
    address = db.Column(db.String(255))
    # Its pin on the map: jobs on its equipment take it, for planning routes.
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class MaintenancePlan(db.Model):
    """Service a piece of equipment needs again and again: every N days, weeks or months. The daily
    run creates its job when it comes due (lead_days ahead) and sends the reminders, once per due date
    (reminded_for); completing that job moves next_due on (app/services/equipment.py)."""

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    machine_id = db.Column(db.Integer, db.ForeignKey("machine.id"), nullable=False, index=True)
    title = db.Column(db.String(150), nullable=False)
    job_type = db.Column(db.String(80))
    # What brings it due: a date ("date"), a meter reading ("reading"), or whichever comes first ("either").
    trigger = db.Column(db.String(10), nullable=False, default="date", server_default="date")
    # By date: every N days, weeks or months, next on next_due (empty for a plan by reading only).
    every = db.Column(db.Integer)
    unit = db.Column(db.String(10))  # days, weeks, months
    next_due = db.Column(db.Date, index=True)
    # By reading: every `every_reading` on the meter ("every 250 engine hours"), next at next_reading.
    meter_id = db.Column(db.Integer, db.ForeignKey("meter.id"), nullable=True, index=True)
    every_reading = db.Column(db.Numeric(14, 2))
    next_reading = db.Column(db.Numeric(14, 2))
    # The next_reading its job and reminders were sent for (once each, like reminded_for).
    reminded_reading = db.Column(db.Numeric(14, 2))
    lead_days = db.Column(db.Integer, nullable=False, default=7, server_default="7")
    active = db.Column(db.Boolean, nullable=False, default=True, server_default="1")
    last_done = db.Column(db.Date)
    reminded_for = db.Column(db.Date)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class Meter(db.Model):
    """Something on a piece of equipment that counts up: engine hours, kilometres, cycles."""

    __table_args__ = (db.UniqueConstraint("machine_id", "name", name="uq_meter_machine_name"),)

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    machine_id = db.Column(db.Integer, db.ForeignKey("machine.id"), nullable=False, index=True)
    name = db.Column(db.String(80), nullable=False)
    unit = db.Column(db.String(10), nullable=False)  # hours, km, miles, cycles
    active = db.Column(db.Boolean, nullable=False, default=True, server_default="1")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class MeterReading(db.Model):
    """A reading, never lower than the one before unless it records a reset (meter replaced or
    zeroed). Taken on a job's worksheet or on the equipment's page; never deleted."""

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    meter_id = db.Column(db.Integer, db.ForeignKey("meter.id"), nullable=False, index=True)
    value = db.Column(db.Numeric(14, 2), nullable=False)
    reading_at = db.Column(db.DateTime, nullable=False, index=True)
    is_reset = db.Column(db.Boolean, nullable=False, default=False, server_default="0")
    note = db.Column(db.String(200))
    job_id = db.Column(db.Integer, db.ForeignKey("job.id"), nullable=True, index=True)
    recorded_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
