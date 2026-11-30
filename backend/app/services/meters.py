"""Meters on equipment (engine hours, kilometres, cycles) and maintenance that follows them.

A reading is never lower than the one before it, unless it records a reset (the meter was replaced
or zeroed): then plans on the meter keep the same distance to go from the new value. A plan "by
reading" comes due within 10% of its interval before `next_reading` and is overdue once a reading
reaches it; the reading that brings it due creates its job and sends the reminders, once per
`next_reading`. Completing the job moves next_reading on from the latest reading.
"""
from decimal import Decimal, InvalidOperation

from app import db
from app.models.company import Company
from app.models.equipment import MaintenancePlan, Meter, MeterReading
from app.models.job import Job
from app.models.machine import Machine
from app.models.user import User
from app.utils.validation import ValidationError
from app.i18n import N_, _, local_time

UNITS = ("hours", "km", "miles", "cycles")
UNIT_WORDS = {"hours": N_("hours"), "km": N_("km"), "miles": N_("miles"), "cycles": N_("cycles")}
DUE_SHARE = Decimal("0.1")
MAX_VALUE = Decimal("999999999999")


def parse_number(data, field, label, required=True, positive=False):
    value = data.get(field)
    if value in (None, ""):
        if required:
            raise ValidationError(_("{label} is required", label=_(label)))
        return None
    if isinstance(value, bool):
        raise ValidationError(_("{label} must be a number", label=_(label)))
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ValidationError(_("{label} must be a number", label=_(label))) from None
    if not number.is_finite() or number < 0 or number > MAX_VALUE or (positive and number <= 0):
        raise ValidationError(_("{label} must be a number from 0 up", label=_(label)) if not positive else _("{label} must be more than 0", label=_(label)))
    return number.quantize(Decimal("0.01"))


def show(value):
    """12.50 -> "12.5", 300.00 -> "300"."""
    if value is None:
        return None
    number = Decimal(value).normalize()
    return f"{number:f}"


def latest(meter, before=None):
    query = MeterReading.query.filter_by(meter_id=meter.id)
    if before is not None:
        query = query.filter(MeterReading.reading_at <= before)
    return query.order_by(MeterReading.reading_at.desc(), MeterReading.id.desc()).first()


def record_reading(meter, user, value, at, reset=False, note=None, job=None):
    """Save a reading after checking it against its neighbours in time, then bring due any plans
    it reaches. Returns the reading."""
    before = latest(meter, at)
    after = (
        MeterReading.query.filter(MeterReading.meter_id == meter.id, MeterReading.reading_at > at)
        .order_by(MeterReading.reading_at, MeterReading.id)
        .first()
    )
    if not reset and before and value < before.value:
        raise ValidationError(
            _(
                "This reading ({value}) is lower than the last one ({last} on {date}). If the meter was reset or replaced, mark the reading as a reset.",
                value=show(value),
                last=show(before.value),
                date=local_time(before.reading_at),
            ),
            409,
        )
    if after and not after.is_reset and value > after.value:
        raise ValidationError(
            _("This reading ({value}) is higher than a later one ({later} on {date}).", value=show(value), later=show(after.value), date=local_time(after.reading_at)),
            409,
        )
    reading = MeterReading(
        company_id=meter.company_id,
        meter_id=meter.id,
        value=value,
        reading_at=at,
        is_reset=reset,
        note=note,
        job_id=job.id if job else None,
        recorded_by=user.id if user else None,
    )
    db.session.add(reading)
    if reset and before and after is None:
        # The plans keep the same distance to go, counted from the new value.
        for plan in MaintenancePlan.query.filter_by(meter_id=meter.id).all():
            if plan.next_reading is not None:
                plan.next_reading = max(Decimal(0), plan.next_reading - before.value) + value
                plan.reminded_reading = None
    db.session.flush()
    check_plans(meter)
    return reading


def current_value(meter_id):
    meter = db.session.get(Meter, meter_id) if meter_id else None
    last = latest(meter) if meter else None
    return last.value if last else None


def reading_state(plan):
    """overdue, due (within 10% of the interval) or scheduled, by the plan's meter; None without one."""
    if plan.trigger not in ("reading", "either") or not plan.meter_id or plan.next_reading is None:
        return None
    value = current_value(plan.meter_id)
    if value is None:
        return "scheduled"
    if value >= plan.next_reading:
        return "overdue"
    if value >= plan.next_reading - (plan.every_reading or 0) * DUE_SHARE:
        return "due"
    return "scheduled"


def check_plans(meter):
    """A reading that brings plans due: their job (unless one is open) and the reminders, once."""
    from app.services.billing import has_feature
    from app.services.equipment import create_plan_job, open_job, tell

    if not has_feature(meter.company_id, "maintenance"):
        return 0
    company = db.session.get(Company, meter.company_id)
    machine = db.session.get(Machine, meter.machine_id)
    sent = 0
    for plan in MaintenancePlan.query.filter(
        MaintenancePlan.meter_id == meter.id, MaintenancePlan.active.is_(True), MaintenancePlan.trigger.in_(("reading", "either"))
    ).all():
        if reading_state(plan) not in ("due", "overdue") or plan.reminded_reading == plan.next_reading:
            continue
        if not open_job(plan):
            from app.services.automations import fire

            fire("service_due", plan.company_id, job=create_plan_job(plan))
        plan.reminded_reading = plan.next_reading
        values = {
            "title": plan.title,
            "machine": machine.name,
            "reading": f"{show(plan.next_reading)} {meter.unit}",
            "now": f"{show(current_value(meter.id))} {meter.unit}",
            "meter": meter.name,
        }
        for boss in User.query.filter_by(company_id=meter.company_id, role="boss", removed_at=None).all():
            tell(boss, company, N_("Service due"), N_("{title} for {machine} is due at {reading} on its {meter} (now {now}). Its job is waiting to be assigned."), f"/equipment/{machine.id}", **values)
        for person in User.query.filter_by(company_id=meter.company_id, customer_id=machine.customer_id, role="customer", removed_at=None).all():
            tell(person, company, N_("Service due"), N_("{title} for your {machine} is due at {reading} on its {meter} (now {now}). We'll be in touch to arrange the visit."), f"/equipment/{machine.id}", **values)
        from app.services.sms import text_customer

        text_customer(machine.customer_id, "service_due", N_("{company}: {title} for your {machine} is due at {reading}."), title=plan.title, machine=machine.name, reading=values["reading"])
        sent += 1
    return sent


def reading_done(plan):
    """The plan's job was done: the next service is one interval on from the latest reading."""
    if plan.meter_id is None or plan.every_reading is None:
        return
    base = current_value(plan.meter_id)
    if base is None:
        base = (plan.next_reading or plan.every_reading) - plan.every_reading
    plan.next_reading = base + plan.every_reading
    plan.reminded_reading = None


def meter_out(meter, limit=50):
    readings = (
        MeterReading.query.filter_by(meter_id=meter.id).order_by(MeterReading.reading_at.desc(), MeterReading.id.desc()).limit(limit).all()
    )
    ids = {reading.recorded_by for reading in readings if reading.recorded_by}
    names = {person.id: person.name for person in User.query.filter(User.id.in_(ids)).all()} if ids else {}
    return {
        "id": meter.id,
        "name": meter.name,
        "unit": meter.unit,
        "active": meter.active,
        "current": show(readings[0].value) if readings else None,
        "current_at": readings[0].reading_at.isoformat() if readings else None,
        # Newest first, at most `limit`.
        "readings": [
            {
                "id": reading.id,
                "value": show(reading.value),
                "reading_at": reading.reading_at.isoformat(),
                "is_reset": reading.is_reset,
                "note": reading.note,
                "job_id": reading.job_id,
                "recorded_by": names.get(reading.recorded_by),
            }
            for reading in readings
        ],
    }


def job_meters(job):
    """The meters on a job's equipment, for its worksheet: the current value only."""
    if not job.machine_id:
        return []
    meters = Meter.query.filter_by(machine_id=job.machine_id, active=True).order_by(Meter.name).all()
    out = []
    for meter in meters:
        last = latest(meter)
        out.append({"id": meter.id, "name": meter.name, "unit": meter.unit, "current": show(last.value) if last else None, "current_at": last.reading_at.isoformat() if last else None})
    return out


