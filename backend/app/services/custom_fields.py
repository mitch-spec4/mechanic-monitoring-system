"""Custom fields and custom statuses (Business plan).

Fields: a company adds text, number, date or choice fields to its jobs, equipment and customers.
A record keeps its values in `custom`, {"<field id>": value}: text and choices as text, numbers as
numbers, dates as "YYYY-MM-DD". A switched-off field keeps its values but isn't shown or edited.
Customers only see fields marked customer_visible.

Statuses: a custom status names a stage of a core status ("Waiting for parts" is Paused). It can
only be set while the job is in that core status, and is cleared whenever the core status changes,
so the state machine and every report go on using the core status.
"""
from datetime import date
from decimal import Decimal, InvalidOperation

from app import db
from app.models.custom import CustomField, CustomStatus
from app.services.billing import has_feature
from app.utils.validation import ValidationError
from app.i18n import _

ENTITIES = ("job", "equipment", "customer")
KINDS = ("text", "number", "date", "choice")
MAX_TEXT = 500


def active_fields(company_id, entity):
    return (
        CustomField.query.filter_by(company_id=company_id, entity=entity, active=True)
        .order_by(CustomField.position, CustomField.id)
        .all()
    )


def read_value(field, value):
    """A value for a field, checked; None clears it."""
    if value in (None, ""):
        return None
    label = field.label
    if field.kind == "text":
        if not isinstance(value, str):
            raise ValidationError(_("{label} must be text", label=label))
        value = value.strip()
        if len(value) > MAX_TEXT:
            raise ValidationError(_("{label} can be at most {count} characters", label=label, count=MAX_TEXT))
        return value or None
    if field.kind == "number":
        if isinstance(value, bool):
            raise ValidationError(_("{label} must be a number", label=label))
        try:
            number = Decimal(str(value).strip())
        except (InvalidOperation, ValueError):
            raise ValidationError(_("{label} must be a number", label=label)) from None
        if not number.is_finite() or abs(number) > Decimal("1e12"):
            raise ValidationError(_("{label} must be a number", label=label))
        return int(number) if number == number.to_integral_value() else float(number)
    if field.kind == "date":
        try:
            return date.fromisoformat(str(value)).isoformat()
        except ValueError:
            raise ValidationError(_("{label} must be a date", label=label)) from None
    if value not in (field.options or []):
        raise ValidationError(_("{label} must be one of: {options}", label=label, options=", ".join(field.options or [])))
    return value


def read_custom(data, company_id, entity, current):
    """{"custom": {"<field id>": value}} merged into the record's values; other keys stay."""
    if "custom" not in data:
        return current or {}
    if not has_feature(company_id, "custom_fields"):
        from app.services.billing import require_feature

        require_feature(company_id, "custom_fields")
    given = data["custom"]
    if not isinstance(given, dict):
        raise ValidationError(_("Send the custom fields as an object."))
    fields = {str(field.id): field for field in active_fields(company_id, entity)}
    values = dict(current or {})
    for key, value in given.items():
        field = fields.get(str(key))
        if not field:
            raise ValidationError(_("Custom field not found"), 404)
        checked = read_value(field, value)
        if checked is None:
            values.pop(str(field.id), None)
        else:
            values[str(field.id)] = checked
    return values


def values_out(record, entity, user):
    """The record's custom fields for this reader: every active field for staff (empty ones too,
    for the edit form), only filled-in customer-visible ones for customers."""
    if not has_feature(record.company_id, "custom_fields"):
        return []
    values = record.custom or {}
    out = []
    for field in active_fields(record.company_id, entity):
        value = values.get(str(field.id))
        if user.role == "customer" and (not field.customer_visible or value is None):
            continue
        out.append({"id": field.id, "label": field.label, "kind": field.kind, "options": field.options or [], "value": value})
    return out


def filter_query(query, model, entity, company_id, args):
    """?field_<id>=value narrows a list to records whose field equals the value (text: any case)."""
    for key, value in args.items():
        if not key.startswith("field_") or value in (None, ""):
            continue
        field = CustomField.query.filter_by(id=int(key[6:]) if key[6:].isdigit() else 0, company_id=company_id, entity=entity).first()
        if not field:
            raise ValidationError(_("Custom field not found"), 404)
        stored = model.custom[str(field.id)].as_string()
        query = query.filter(db.func.lower(stored) == value.lower()) if field.kind in ("text", "choice") else query.filter(stored == value)
    return query


def status_out(job):
    if not job.custom_status_id:
        return None
    status = db.session.get(CustomStatus, job.custom_status_id)
    return {"id": status.id, "name": status.name, "core_status": status.core_status} if status else None


def set_custom_status(job, status_id):
    """Pick a custom status for the job: it must belong to the company and map onto the job's
    current core status. None clears it."""
    if not status_id:
        job.custom_status_id = None
        return
    status = CustomStatus.query.filter_by(id=status_id, company_id=job.company_id, active=True).first()
    if not status:
        raise ValidationError(_("Status not found"), 404)
    if status.core_status != job.status:
        raise ValidationError(_("{name} is a stage of {core}; this job is {status}.", name=status.name, core=_(status.core_status), status=_(job.status)), 409)
    job.custom_status_id = status.id
