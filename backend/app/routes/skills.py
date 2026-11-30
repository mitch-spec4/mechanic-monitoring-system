"""Technicians' skills and certificates, and suggestions for who should do a job (Professional and Business)."""
from flask import Blueprint, jsonify

from app import db
from app.models.job import Job
from app.models.skills import TechnicianSkill
from app.models.user import User
from app.services.billing import require_feature
from app.services.scheduling import suggestions
from app.utils.auth import current_user, roles
from app.utils.validation import ValidationError, iso_date, json_body, text
from app.i18n import _

bp = Blueprint("skills", __name__)
MAX_SKILLS = 40


def skill_out(skill):
    return {"id": skill.id, "name": skill.name, "reference": skill.reference, "expires_on": skill.expires_on.isoformat() if skill.expires_on else None}


def skills_of(user):
    return [skill_out(s) for s in TechnicianSkill.query.filter_by(user_id=user.id).order_by(db.func.lower(TechnicianSkill.name)).all()]


def technician(uid):
    """A technician of the current manager's company; or, for a technician, themselves."""
    user = current_user()
    if user.role == "mechanic" and uid != user.id:
        raise ValidationError(_("Not found."), 404)
    return User.query.filter_by(id=uid, company_id=user.company_id, role="mechanic", removed_at=None).first_or_404()


def own_skill(sid):
    """A skill of a technician the current manager can see (their branch's, for a branch manager)."""
    user = current_user()
    require_feature(user.company_id, "scheduling")
    skill = TechnicianSkill.query.filter_by(id=sid, company_id=user.company_id).first_or_404()
    person = User.query.filter_by(id=skill.user_id, company_id=user.company_id).first()
    if not person:
        raise ValidationError(_("Not found."), 404)
    return skill, person


def name_taken(person, name, exclude=None):
    query = TechnicianSkill.query.filter(TechnicianSkill.user_id == person.id, db.func.lower(TechnicianSkill.name) == name.lower())
    if exclude:
        query = query.filter(TechnicianSkill.id != exclude)
    return query.first() is not None


@bp.get("/users/<int:uid>/skills")
@roles("boss", "mechanic")
def list_skills(uid):
    person = technician(uid)
    require_feature(person.company_id, "scheduling")
    return jsonify(skills=skills_of(person))


@bp.post("/users/<int:uid>/skills")
@roles("boss")
def add_skill(uid):
    person = technician(uid)
    require_feature(person.company_id, "scheduling")
    data = json_body()
    name = text(data, "name", "Skill", required=True, max_length=80)
    if name_taken(person, name):
        raise ValidationError(_("{name} already has {skill}", name=person.name, skill=name), 409)
    if TechnicianSkill.query.filter_by(user_id=person.id).count() >= MAX_SKILLS:
        raise ValidationError(_("A technician can have at most {count} skills", count=MAX_SKILLS))
    db.session.add(
        TechnicianSkill(
            company_id=person.company_id,
            user_id=person.id,
            name=name,
            reference=text(data, "reference", "Certificate number or issuer", max_length=120),
            expires_on=iso_date(data, "expires_on", "Expires on"),
        )
    )
    db.session.commit()
    return jsonify(skills=skills_of(person)), 201


@bp.patch("/skills/<int:sid>")
@roles("boss")
def update_skill(sid):
    skill, person = own_skill(sid)
    data = json_body()
    if "name" in data:
        name = text(data, "name", "Skill", required=True, max_length=80)
        if name_taken(person, name, exclude=skill.id):
            raise ValidationError(_("{name} already has {skill}", name=person.name, skill=name), 409)
        skill.name = name
    if "reference" in data:
        skill.reference = text(data, "reference", "Certificate number or issuer", max_length=120)
    if "expires_on" in data:
        skill.expires_on = iso_date(data, "expires_on", "Expires on")
        # A renewed certificate gets its own reminder.
        skill.reminded_for = None
    db.session.commit()
    return jsonify(skills=skills_of(person))


@bp.delete("/skills/<int:sid>")
@roles("boss")
def delete_skill(sid):
    skill, person = own_skill(sid)
    db.session.delete(skill)
    db.session.commit()
    return jsonify(skills=skills_of(person))


@bp.get("/jobs/<int:jid>/suggestions")
@roles("boss")
def job_suggestions(jid):
    """Technicians ranked for this job, with the reasons; the manager chooses."""
    user = current_user()
    require_feature(user.company_id, "scheduling")
    job = Job.query.filter_by(id=jid, company_id=user.company_id).first_or_404()
    return jsonify(suggestions=suggestions(job))
