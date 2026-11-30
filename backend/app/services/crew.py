"""Crew jobs: a lead technician (Job.mechanic_id) and any number of crew members.

The lead moves the job through its statuses; every technician on the job sees it, works its
worksheet and clocks their own time on it. Staff notes can @mention colleagues to notify them.
"""
from app import db
from app.models.crew import JobCrewMember
from app.models.job import Job
from app.models.user import User
from app.utils.validation import ValidationError
from app.i18n import _


def crew_ids(job):
    """The crew members' IDs (the lead is not one of them)."""
    return [row.user_id for row in JobCrewMember.query.filter_by(job_id=job.id).order_by(JobCrewMember.id).all()]


def on_job(job, user_id):
    """The lead or a crew member."""
    if not user_id:
        return False
    if job.mechanic_id == user_id:
        return True
    return JobCrewMember.query.filter_by(job_id=job.id, user_id=user_id).first() is not None


def crew_job_ids(user_id):
    return db.select(JobCrewMember.job_id).where(JobCrewMember.user_id == user_id)


def technician_jobs(query, user_id):
    """Narrow a Job query to the jobs a technician leads or is on the crew of."""
    return query.filter(db.or_(Job.mechanic_id == user_id, Job.id.in_(crew_job_ids(user_id))))


def crew_out(job, names=None):
    ids = crew_ids(job)
    if names is None:
        names = {u.id: u.name for u in User.query.filter(User.id.in_(ids)).all()} if ids else {}
    return [{"id": uid, "name": names.get(uid)} for uid in ids]


def crew_by_job(job_ids):
    """{job id: [{id, name}]} for many jobs at once (lists)."""
    job_ids = list(job_ids)
    if not job_ids:
        return {}
    rows = JobCrewMember.query.filter(JobCrewMember.job_id.in_(job_ids)).order_by(JobCrewMember.id).all()
    ids = {row.user_id for row in rows}
    names = {u.id: u.name for u in User.query.filter(User.id.in_(ids)).all()} if ids else {}
    found = {}
    for row in rows:
        found.setdefault(row.job_id, []).append({"id": row.user_id, "name": names.get(row.user_id)})
    return found


def staff_members(company_id, ids):
    """Managers and technicians of this company, still on the team, for the given IDs."""
    if not isinstance(ids, list) or any(not isinstance(i, int) or isinstance(i, bool) for i in ids):
        raise ValidationError(_("Send the people as a list of IDs."))
    ids = list(dict.fromkeys(ids))
    if not ids:
        return []
    people = User.query.filter(
        User.id.in_(ids), User.company_id == company_id, User.role.in_(("boss", "mechanic")), User.removed_at.is_(None)
    ).all()
    if len(people) != len(ids):
        raise ValidationError(_("Person not found"), 404)
    by_id = {person.id: person for person in people}
    return [by_id[i] for i in ids]


def read_mentions(data, company_id, author):
    """The colleagues a note @mentions ({mentions: [user ids]}), never the author themselves."""
    if "mentions" not in data or data["mentions"] in (None, []):
        return []
    return [person for person in staff_members(company_id, data["mentions"]) if person.id != author.id]
