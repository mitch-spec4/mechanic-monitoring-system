"""Managers' custom fields and custom statuses (Business plan)."""
from flask import Blueprint, jsonify

from app import db
from app.models.constants import JOB_STATUSES
from app.models.custom import CustomField, CustomStatus
from app.models.job import Job
from app.services.billing import require_feature
from app.services.custom_fields import ENTITIES, KINDS
from app.utils.auth import current_user, roles
from app.utils.validation import ValidationError, choice, json_body, text
from app.i18n import _

bp = Blueprint("custom", __name__)
MAX_FIELDS = 30
MAX_OPTIONS = 30
MAX_STATUSES = 30


def field_out(field):
    return {
        "id": field.id,
        "entity": field.entity,
        "label": field.label,
        "kind": field.kind,
        "options": field.options or [],
        "customer_visible": field.customer_visible,
        "active": field.active,
        "position": field.position,
    }


def status_out(status):
    return {"id": status.id, "name": status.name, "core_status": status.core_status, "active": status.active, "position": status.position}


def everything(company_id):
    fields = CustomField.query.filter_by(company_id=company_id).order_by(CustomField.entity, CustomField.position, CustomField.id).all()
    statuses = CustomStatus.query.filter_by(company_id=company_id).order_by(CustomStatus.position, CustomStatus.id).all()
    return {"fields": [field_out(f) for f in fields], "statuses": [status_out(s) for s in statuses], "core_statuses": list(JOB_STATUSES)}


def read_options(data):
    value = data.get("options") or []
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ValidationError(_("Choices must be a list"))
    options = []
    for item in value:
        item = item.strip()
        if item and item.lower() not in (known.lower() for known in options):
            if len(item) > 80:
                raise ValidationError(_("A choice can be at most {count} characters", count=80))
            options.append(item)
    if not options:
        raise ValidationError(_("Add at least one choice"))
    if len(options) > MAX_OPTIONS:
        raise ValidationError(_("A field can have at most {count} choices", count=MAX_OPTIONS))
    return options


def flag(data, key, label):
    if not isinstance(data[key], bool):
        raise ValidationError(_("{label} must be one of: {options}", label=_(label), options="true, false"))
    return data[key]


@bp.get("")
@roles("boss", "mechanic")
def list_all():
    """Managers manage both lists; technicians read the statuses they can pick."""
    user = current_user()
    require_feature(user.company_id, "custom_fields")
    return jsonify(**everything(user.company_id))


@bp.post("/fields")
@roles("boss")
def add_field():
    user = current_user()
    require_feature(user.company_id, "custom_fields")
    data = json_body()
    entity = choice(data, "entity", ENTITIES, "For")
    kind = choice(data, "kind", KINDS, "Kind", default="text")
    if not entity:
        raise ValidationError(_("{label} is required", label=_("For")))
    label = text(data, "label", "Label", required=True, max_length=80)
    if CustomField.query.filter(CustomField.company_id == user.company_id, CustomField.entity == entity, db.func.lower(CustomField.label) == label.lower()).first():
        raise ValidationError(_("{label} is already on the list", label=label), 409)
    if CustomField.query.filter_by(company_id=user.company_id).count() >= MAX_FIELDS:
        raise ValidationError(_("A company can have at most {count} custom fields", count=MAX_FIELDS))
    last = db.session.query(db.func.max(CustomField.position)).filter_by(company_id=user.company_id, entity=entity).scalar() or 0
    db.session.add(
        CustomField(
            company_id=user.company_id,
            entity=entity,
            kind=kind,
            label=label,
            options=read_options(data) if kind == "choice" else [],
            customer_visible=flag(data, "customer_visible", "Customers can see it") if "customer_visible" in data else False,
            position=last + 1,
        )
    )
    db.session.commit()
    return jsonify(**everything(user.company_id)), 201


@bp.patch("/fields/<int:fid>")
@roles("boss")
def update_field(fid):
    """Rename, change the choices (values already given stay), show to customers, switch off.
    The kind can't change: values already given would no longer fit it."""
    user = current_user()
    require_feature(user.company_id, "custom_fields")
    field = CustomField.query.filter_by(id=fid, company_id=user.company_id).first_or_404()
    data = json_body()
    if "label" in data:
        label = text(data, "label", "Label", required=True, max_length=80)
        taken = CustomField.query.filter(
            CustomField.company_id == user.company_id, CustomField.entity == field.entity, CustomField.id != field.id, db.func.lower(CustomField.label) == label.lower()
        ).first()
        if taken:
            raise ValidationError(_("{label} is already on the list", label=label), 409)
        field.label = label
    if "options" in data and field.kind == "choice":
        field.options = read_options(data)
    if "customer_visible" in data:
        field.customer_visible = flag(data, "customer_visible", "Customers can see it")
    if "active" in data:
        field.active = flag(data, "active", "Active")
    db.session.commit()
    return jsonify(**everything(user.company_id))


@bp.post("/statuses")
@roles("boss")
def add_status():
    user = current_user()
    require_feature(user.company_id, "custom_fields")
    data = json_body()
    name = text(data, "name", "Name", required=True, max_length=60)
    core = choice(data, "core_status", tuple(s for s in JOB_STATUSES if s not in ("Completed", "Cancelled")), "Stage of")
    if not core:
        raise ValidationError(_("{label} is required", label=_("Stage of")))
    if name.lower() in (status.lower() for status in JOB_STATUSES) or CustomStatus.query.filter(
        CustomStatus.company_id == user.company_id, db.func.lower(CustomStatus.name) == name.lower()
    ).first():
        raise ValidationError(_("{label} is already on the list", label=name), 409)
    if CustomStatus.query.filter_by(company_id=user.company_id).count() >= MAX_STATUSES:
        raise ValidationError(_("A company can have at most {count} custom statuses", count=MAX_STATUSES))
    last = db.session.query(db.func.max(CustomStatus.position)).filter_by(company_id=user.company_id).scalar() or 0
    db.session.add(CustomStatus(company_id=user.company_id, name=name, core_status=core, position=last + 1))
    db.session.commit()
    return jsonify(**everything(user.company_id)), 201


# The stages most service companies want: a job waiting on approval, on the customer, or on someone else.
USUAL_STAGES = (("Pending approval", "Pending"), ("Waiting for customer", "Paused"), ("Waiting for external service", "Paused"))


@bp.post("/statuses/usual")
@roles("boss")
def add_usual_statuses():
    """Adds the usual stages that aren't on the list yet (and stays under the limit)."""
    user = current_user()
    require_feature(user.company_id, "custom_fields")
    have = {status.name.lower() for status in CustomStatus.query.filter_by(company_id=user.company_id)}
    room = MAX_STATUSES - len(have)
    last = db.session.query(db.func.max(CustomStatus.position)).filter_by(company_id=user.company_id).scalar() or 0
    for name, core in USUAL_STAGES:
        if name.lower() in have or room <= 0:
            continue
        last, room = last + 1, room - 1
        db.session.add(CustomStatus(company_id=user.company_id, name=name, core_status=core, position=last))
    db.session.commit()
    return jsonify(**everything(user.company_id))


@bp.patch("/statuses/<int:sid>")
@roles("boss")
def update_status(sid):
    """Rename or switch off. Switching one off takes it off the jobs that show it (their core
    status is unchanged)."""
    user = current_user()
    require_feature(user.company_id, "custom_fields")
    status = CustomStatus.query.filter_by(id=sid, company_id=user.company_id).first_or_404()
    data = json_body()
    if "name" in data:
        name = text(data, "name", "Name", required=True, max_length=60)
        taken = CustomStatus.query.filter(CustomStatus.company_id == user.company_id, CustomStatus.id != status.id, db.func.lower(CustomStatus.name) == name.lower()).first()
        if taken or name.lower() in (core.lower() for core in JOB_STATUSES):
            raise ValidationError(_("{label} is already on the list", label=name), 409)
        status.name = name
    if "active" in data:
        status.active = flag(data, "active", "Active")
        if not status.active:
            Job.query.filter_by(custom_status_id=status.id).update({"custom_status_id": None})
    db.session.commit()
    return jsonify(**everything(user.company_id))
