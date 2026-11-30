"""Workflow automations: managers' rules and their log (Business plan)."""
from flask import Blueprint, jsonify

from app import db
from app.models.automation import AutomationRule, AutomationRun
from app.models.constants import PRIORITIES
from app.models.customer import Customer
from app.models.user import User
from app.services.automations import ACTIONS, CONDITIONS, RECIPIENTS, STATUSES, TRIGGERS, ensure_presets, rule_out, run_out
from app.services.billing import require_feature
from app.utils.auth import current_user, roles
from app.utils.validation import ValidationError, choice, integer, json_body, text
from app.i18n import _

bp = Blueprint("automations", __name__)
MAX_RULES = 50
LOG_SIZE = 100


def options():
    return {
        "triggers": [{"key": key, "label": _(label)} for key, label in TRIGGERS.items()],
        "actions": [{"key": key, "label": _(label)} for key, label in ACTIONS.items()],
        "recipients": [{"key": key, "label": _(label)} for key, label in RECIPIENTS.items()],
        "statuses": list(STATUSES),
        "priorities": list(PRIORITIES),
    }


def listing(company_id):
    rules = AutomationRule.query.filter_by(company_id=company_id).order_by(AutomationRule.id).all()
    runs = AutomationRun.query.filter_by(company_id=company_id).order_by(AutomationRun.created_at.desc(), AutomationRun.id.desc()).limit(LOG_SIZE).all()
    names = {rule.id: rule.name for rule in rules}
    return {"rules": [rule_out(rule) for rule in rules], "log": [run_out(run, names) for run in runs]}


def read_rule(data, company_id, rule=None):
    fields = {}
    if rule is None or "name" in data:
        fields["name"] = text(data, "name", "Name", required=True, max_length=120)
    trigger = choice(data, "trigger", tuple(TRIGGERS), "When", default=rule.trigger if rule else None)
    action = choice(data, "action", tuple(ACTIONS), "Then", default=rule.action if rule else None)
    if not trigger:
        raise ValidationError(_("{label} is required", label=_("When")))
    if not action:
        raise ValidationError(_("{label} is required", label=_("Then")))
    fields.update(trigger=trigger, action=action)
    if "conditions" in data or rule is None:
        given = data.get("conditions") or {}
        if not isinstance(given, dict) or set(given) - set(CONDITIONS):
            raise ValidationError(_("Conditions can only be: {options}", options=", ".join(CONDITIONS)))
        conditions = {}
        for key in ("job_type", "equipment_type"):
            value = text(given, key, max_length=80)
            if value:
                conditions[key] = value
        priority = choice(given, "priority", PRIORITIES)
        if priority:
            conditions["priority"] = priority
        customer_id = integer(given, "customer_id", "Customer")
        if customer_id:
            if not Customer.query.filter_by(id=customer_id, company_id=company_id).first():
                raise ValidationError(_("Customer not found"), 404)
            conditions["customer_id"] = customer_id
        fields["conditions"] = conditions
    given = data.get("params", rule.params if rule else {}) or {}
    if not isinstance(given, dict):
        raise ValidationError(_("Send the request as JSON."))
    params = {}
    if action in ("email_customer", "email_staff", "notify_role"):
        params["message"] = text(given, "message", "Message", required=True, max_length=1000)
    if action in ("email_staff", "notify_role"):
        params["to"] = choice(given, "to", tuple(RECIPIENTS), "Who", default="managers")
    if action == "assign_technician":
        mechanic_id = integer(given, "mechanic_id", "Technician", required=True)
        if not User.query.filter_by(id=mechanic_id, company_id=company_id, role="mechanic", removed_at=None).first():
            raise ValidationError(_("Technician not found"), 404)
        params["mechanic_id"] = mechanic_id
    if action == "change_status":
        status = choice(given, "status", STATUSES, "Status")
        if not status:
            raise ValidationError(_("{label} is required", label=_("Status")))
        params["status"] = status
    if action in ("assign_technician", "change_status") and trigger == "request_received":
        raise ValidationError(_("A request has no job yet: pick another action."))
    fields["params"] = params
    if "enabled" in data:
        if not isinstance(data["enabled"], bool):
            raise ValidationError(_("{label} must be one of: {options}", label=_("Active"), options="true, false"))
        fields["enabled"] = data["enabled"]
    return fields


@bp.get("")
@roles("boss")
def list_rules():
    user = current_user()
    require_feature(user.company_id, "automations")
    ensure_presets(user.company_id)
    db.session.commit()
    return jsonify(**listing(user.company_id), options=options())


@bp.post("")
@roles("boss")
def create_rule():
    user = current_user()
    require_feature(user.company_id, "automations")
    if AutomationRule.query.filter_by(company_id=user.company_id).count() >= MAX_RULES:
        raise ValidationError(_("A company can have at most {count} rules", count=MAX_RULES))
    db.session.add(AutomationRule(company_id=user.company_id, **read_rule(json_body(), user.company_id)))
    db.session.commit()
    return jsonify(**listing(user.company_id)), 201


@bp.patch("/<int:rid>")
@roles("boss")
def update_rule(rid):
    user = current_user()
    require_feature(user.company_id, "automations")
    rule = AutomationRule.query.filter_by(id=rid, company_id=user.company_id).first_or_404()
    for key, value in read_rule(json_body(), user.company_id, rule).items():
        setattr(rule, key, value)
    db.session.commit()
    return jsonify(**listing(user.company_id))


@bp.delete("/<int:rid>")
@roles("boss")
def delete_rule(rid):
    """The rule goes; its log lines stay, without it."""
    user = current_user()
    rule = AutomationRule.query.filter_by(id=rid, company_id=user.company_id).first_or_404()
    AutomationRun.query.filter_by(rule_id=rule.id).update({"rule_id": None})
    db.session.delete(rule)
    db.session.commit()
    return jsonify(**listing(user.company_id))
