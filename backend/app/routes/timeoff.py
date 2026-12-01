"""Technicians' days away: managers record them for anyone, technicians for themselves."""
from flask import Blueprint, jsonify

from app import db
from app.i18n import N_, _
from app.models.timeoff import TimeOff
from app.models.user import User
from app.services.equipment import company_today
from app.models.company import Company
from app.utils.auth import current_user, roles
from app.utils.validation import ValidationError, integer, iso_date, json_body, text

bp = Blueprint("timeoff", __name__)
MAX_DAYS = 366


def out(row, name):
    return {"id": row.id, "user_id": row.user_id, "name": name, "start_on": row.start_on.isoformat(), "end_on": row.end_on.isoformat(), "reason": row.reason}


@bp.get("")
@roles("boss", "mechanic")
def list_time_off():
    """Days away that haven't finished yet (a technician sees their own)."""
    user = current_user()
    today = company_today(db.session.get(Company, user.company_id))
    query = TimeOff.query.filter(TimeOff.company_id == user.company_id, TimeOff.end_on >= today)
    if user.role == "mechanic":
        query = query.filter(TimeOff.user_id == user.id)
    rows = query.order_by(TimeOff.start_on).limit(500).all()
    names = {person.id: person.name for person in User.query.filter(User.id.in_({row.user_id for row in rows} or {0})).all()}
    return jsonify(time_off=[out(row, names.get(row.user_id, "")) for row in rows])


@bp.post("")
@roles("boss", "mechanic")
def add_time_off():
    user = current_user()
    data = json_body()
    person_id = user.id if user.role == "mechanic" else integer(data, "user_id", "Technician", required=True)
    person = User.query.filter_by(id=person_id, company_id=user.company_id, role="mechanic", removed_at=None).first()
    if not person:
        raise ValidationError(_("Technician not found"), 404)
    start, end = iso_date(data, "start_on", "First day"), iso_date(data, "end_on", "Last day")
    if not start or not end:
        raise ValidationError(_("Choose the first and last day"))
    if end < start or (end - start).days >= MAX_DAYS:
        raise ValidationError(_("The last day must be on or after the first, within a year"))
    row = TimeOff(company_id=user.company_id, user_id=person.id, start_on=start, end_on=end, reason=text(data, "reason", N_("Reason"), max_length=120), created_by=user.id)
    db.session.add(row)
    db.session.commit()
    return jsonify(time_off=out(row, person.name)), 201


@bp.delete("/<int:row_id>")
@roles("boss", "mechanic")
def remove_time_off(row_id):
    user = current_user()
    row = TimeOff.query.filter_by(id=row_id, company_id=user.company_id).first()
    if not row or (user.role == "mechanic" and row.user_id != user.id):
        raise ValidationError(_("Not found"), 404)
    db.session.delete(row)
    db.session.commit()
    return jsonify(ok=True)
