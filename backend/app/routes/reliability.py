"""Failure codes, downtime and the reliability report (Business plan)."""
import io
from datetime import timedelta

from flask import Blueprint, jsonify, request, send_file

from app import db
from app.models.company import Company
from app.models.job import Job
from app.models.reliability import Downtime, FailureCode
from app.models.user import User
from app.services import audit
from app.services.billing import require_feature
from app.services.equipment import company_today
from app.services.reliability import KINDS, codes_out, downtime_out, ensure_codes, job_failure, open_downtime, report
from app.services.reliability_export import to_pdf, to_xlsx
from app.services.sync import happened_at
from app.services.worksheet import record_event
from app.utils.auth import current_user, limited, roles
from app.utils.validation import ValidationError, choice, integer, iso_date, json_body, text
from app.i18n import _, speaking

bp = Blueprint("reliability", __name__)

MAX_DAYS = 366
DEFAULT_DAYS = 90
FORMATS = {
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", to_xlsx),
    "pdf": ("application/pdf", to_pdf),
}


# ---------- Failure codes ----------


@bp.get("/failure-codes")
@roles("boss", "mechanic")
def list_codes():
    user = current_user()
    require_feature(user.company_id, "reliability")
    ensure_codes(user.company_id)
    db.session.commit()
    return jsonify(codes=codes_out(user.company_id))


def label_taken(company_id, kind, label, exclude=None):
    query = FailureCode.query.filter(FailureCode.company_id == company_id, FailureCode.kind == kind, db.func.lower(FailureCode.label) == label.lower())
    if exclude:
        query = query.filter(FailureCode.id != exclude)
    return query.first() is not None


@bp.post("/failure-codes")
@roles("boss")
def add_code():
    user = current_user()
    require_feature(user.company_id, "reliability")
    ensure_codes(user.company_id)
    data = json_body()
    kind = choice(data, "kind", KINDS, "Kind")
    if not kind:
        raise ValidationError(_("{label} is required", label=_("Kind")))
    label = text(data, "label", "Label", required=True, max_length=120)
    if label_taken(user.company_id, kind, label):
        raise ValidationError(_("{label} is already on the list", label=label), 409)
    last = db.session.query(db.func.max(FailureCode.position)).filter_by(company_id=user.company_id, kind=kind).scalar() or 0
    db.session.add(FailureCode(company_id=user.company_id, kind=kind, label=label, position=last + 1))
    db.session.commit()
    return jsonify(codes=codes_out(user.company_id)), 201


@bp.patch("/failure-codes/<int:cid>")
@roles("boss")
def update_code(cid):
    """Rename a code (jobs that have it show the new name) or switch it off (it stays on those jobs)."""
    user = current_user()
    require_feature(user.company_id, "reliability")
    code = FailureCode.query.filter_by(id=cid, company_id=user.company_id).first_or_404()
    data = json_body()
    if "label" in data:
        label = text(data, "label", "Label", required=True, max_length=120)
        if label_taken(user.company_id, code.kind, label, exclude=code.id):
            raise ValidationError(_("{label} is already on the list", label=label), 409)
        code.label = label
    if "active" in data:
        if not isinstance(data["active"], bool):
            raise ValidationError(_("{label} must be one of: {options}", label=_("Active"), options="true, false"))
        code.active = data["active"]
    db.session.commit()
    return jsonify(codes=codes_out(user.company_id))


# ---------- A job's failure codes ----------


FIELDS = {"problem": "failure_problem_id", "cause": "failure_cause_id", "action": "failure_action_id"}


@bp.put("/jobs/<int:jid>/failure")
@roles("boss", "mechanic")
def set_failure(jid):
    """{problem, cause, action}: code IDs (or null) from the company's list, for the worksheet."""
    from app.routes.worksheet import job_detail, load_job, worksheet_job

    user = current_user()
    require_feature(user.company_id, "reliability")
    job = worksheet_job(jid) if user.role == "mechanic" else load_job(jid)
    if user.role == "boss" and job.status == "Cancelled":
        raise ValidationError(_("This job was cancelled."), 409)
    data = json_body()
    changed = []
    for kind, field in FIELDS.items():
        if kind not in data:
            continue
        code_id = integer(data, kind, kind.capitalize())
        if code_id:
            code = FailureCode.query.filter_by(id=code_id, company_id=job.company_id, kind=kind).first()
            # A code switched off can stay on a job that already has it, but isn't picked anew.
            if not code or (not code.active and getattr(job, field) != code.id):
                raise ValidationError(_("Failure code not found"), 404)
        if getattr(job, field) != code_id:
            setattr(job, field, code_id)
            changed.append(kind)
    if changed:
        failure = job_failure(job)
        record_event(job, user, "failure_coded", note=" / ".join(failure[kind]["label"] if failure[kind] else "-" for kind in KINDS))
    db.session.commit()
    return jsonify(job=job_detail(job, user))


# ---------- Downtime ----------


def staff_machine(mid):
    from app.routes.equipment import visible_machine

    return visible_machine(mid)


def linked_job(data, machine, user):
    from app.services.crew import on_job

    job_id = integer(data, "job_id", "Job")
    if not job_id:
        return None
    job = Job.query.filter_by(id=job_id, company_id=machine.company_id, machine_id=machine.id).first()
    if not job or (user.role == "mechanic" and not on_job(job, user.id)):
        raise ValidationError(_("Job not found"), 404)
    return job


def names_for(periods):
    ids = {i for p in periods for i in (p.recorded_by, p.ended_by) if i}
    return {person.id: person.name for person in User.query.filter(User.id.in_(ids)).all()} if ids else {}


def machine_downtime(machine, limit=20):
    periods = Downtime.query.filter_by(machine_id=machine.id).order_by(Downtime.started_at.desc(), Downtime.id.desc()).limit(limit).all()
    names = names_for(periods)
    return [downtime_out(period, names) for period in periods]


@bp.post("/machines/<int:mid>/downtime")
@roles("boss", "mechanic")
def machine_down(mid):
    """The equipment went down: {started_at?, note?, job_id?}. One open period at a time."""
    from app.routes.worksheet import parse_time

    user = current_user()
    require_feature(user.company_id, "reliability")
    machine = staff_machine(mid)
    if open_downtime(machine.id):
        raise ValidationError(_("This equipment is already down."), 409)
    data = json_body()
    started_at = parse_time(data, "started_at", "Down since") or happened_at()
    later = Downtime.query.filter(Downtime.machine_id == machine.id, Downtime.ended_at > started_at).first()
    if later:
        raise ValidationError(_("That's during an earlier time this equipment was down."), 409)
    job = linked_job(data, machine, user)
    period = Downtime(
        company_id=machine.company_id,
        machine_id=machine.id,
        job_id=job.id if job else None,
        started_at=started_at,
        note=text(data, "note", "Note", max_length=300),
        recorded_by=user.id,
    )
    db.session.add(period)
    if job:
        record_event(job, user, "machine_down")
    db.session.commit()
    return jsonify(downtime=machine_downtime(machine)), 201


@bp.patch("/downtime/<int:did>")
@roles("boss", "mechanic")
def update_downtime(did):
    """Back up ({up: true, ended_at?}), or a correction: {started_at, ended_at, note, job_id}.
    Technicians end and note periods; managers can also correct the times of finished ones."""
    from app.routes.worksheet import parse_time

    user = current_user()
    require_feature(user.company_id, "reliability")
    period = Downtime.query.filter_by(id=did, company_id=user.company_id).first_or_404()
    machine = staff_machine(period.machine_id)
    data = json_body()
    if period.ended_at and user.role != "boss":
        raise ValidationError(_("Only a manager can change a finished downtime."), 403)
    if "started_at" in data:
        period.started_at = parse_time(data, "started_at", "Down since", required=True)
    if data.get("up") is True or "ended_at" in data:
        ended_at = parse_time(data, "ended_at", "Back up") or happened_at()
        if not period.ended_at:
            period.ended_by = user.id
        period.ended_at = ended_at
    if period.ended_at and period.ended_at <= period.started_at:
        raise ValidationError(_("Back up must be after down since."))
    if "note" in data:
        period.note = text(data, "note", "Note", max_length=300)
    if "job_id" in data:
        job = linked_job(data, machine, user)
        period.job_id = job.id if job else None
    overlap = Downtime.query.filter(
        Downtime.machine_id == machine.id,
        Downtime.id != period.id,
        Downtime.started_at < (period.ended_at or happened_at() + timedelta(days=3650)),
        db.or_(Downtime.ended_at.is_(None), Downtime.ended_at > period.started_at),
    ).first()
    if overlap:
        raise ValidationError(_("That's during an earlier time this equipment was down."), 409)
    if period.job_id and period.ended_at and data.get("up") is True:
        record_event(db.session.get(Job, period.job_id), user, "machine_up")
    db.session.commit()
    return jsonify(downtime=machine_downtime(machine))


# ---------- The report ----------


def report_for(user):
    require_feature(user.company_id, "reliability")
    company = db.session.get(Company, user.company_id)
    today = company_today(company)
    end = iso_date(request.args, "end", "To") or today
    start = iso_date(request.args, "start", "From") or end - timedelta(days=DEFAULT_DAYS - 1)
    if start > end:
        raise ValidationError(_("The start date must be on or before the end date."))
    if (end - start).days + 1 > MAX_DAYS:
        raise ValidationError(_("Choose at most {days} days.", days=MAX_DAYS))
    return company, report(company, start, end)


@bp.get("/reliability")
@roles("boss")
def reliability():
    _company, data = report_for(current_user())
    return jsonify(reliability=data)


@bp.get("/reliability/export.<kind>")
@roles("boss")
@limited("pdf", "PDF_RATE_LIMIT")
def export(kind):
    if kind not in FORMATS:
        raise ValidationError(_("Not found."), 404)
    user = current_user()
    company, data = report_for(user)
    mimetype, build = FORMATS[kind]
    with speaking(user.language):
        body = build(data, company)
    audit.record("report_exported", user=user, detail=f"Reliability {kind.upper()} {data['range']['start']} - {data['range']['end']}")
    db.session.commit()
    name = f"reliability-{data['range']['start']}-to-{data['range']['end']}.{kind}"
    return send_file(io.BytesIO(body), mimetype=mimetype, as_attachment=True, download_name=name)

