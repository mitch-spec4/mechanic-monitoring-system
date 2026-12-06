"""Smart scheduling: technicians' skills and certificates, and who suits a job best.

A job needs the skills of its service (catalog) and of its job type (Checklists). A technician
has a skill while it hasn't expired (expiring on a day counts through that day). Suggestions rank
the company's technicians for a job by, in order of weight:

- skills: every skill the job needs (a technician missing one is ranked below all who aren't);
- availability: free at a booked visit's time, and clocked in now;
- distance: how far their last position today (clocked in, under 2 hours old) is from the site;
- workload: how many unfinished jobs they already have.

Each comes with short reasons. The manager always makes the choice; assigning someone without a
needed skill is allowed, with a warning.
"""
from datetime import timedelta
from zoneinfo import ZoneInfo

from app import db
from app.models.company import Company
from app.models.job import Job
from app.models.location import Shift
from app.models.service import ServiceTemplate
from app.models.skills import TechnicianSkill
from app.models.timeoff import TimeOff
from app.models.user import User
from app.models.worksheet import ChecklistTemplate
from app.services.booking import local_date
from app.services.email import app_link, layout, send_email
from app.services.equipment import company_today, written_date
from app.services.notifications import notify
from app.services.routing import metres_between, site_positions, where_now
from app.utils.time import utcnow
from app.i18n import N_, _, speaking

UNFINISHED = ("Assigned", "Accepted", "In Progress", "Paused")
REMIND_DAYS = 30
DEFAULT_VISIT = timedelta(hours=2)


def required_skills(job):
    """The skills a job needs, from its service and its job type, without repeats (any case)."""
    names = []
    if job.service_id:
        service = db.session.get(ServiceTemplate, job.service_id)
        names += (service.skills or []) if service else []
    if job.job_type:
        template = ChecklistTemplate.query.filter(
            ChecklistTemplate.company_id == job.company_id, db.func.lower(ChecklistTemplate.job_type) == job.job_type.lower()
        ).first()
        names += (template.skills or []) if template else []
    unique = []
    for name in names:
        if name.lower() not in (known.lower() for known in unique):
            unique.append(name)
    return unique


def current_skills(user_ids, on_day):
    """{user_id: {lower-case name}} of the skills that haven't expired on that day."""
    found = {user_id: set() for user_id in user_ids}
    if not user_ids:
        return found
    for skill in TechnicianSkill.query.filter(TechnicianSkill.user_id.in_(user_ids)).all():
        if skill.expires_on is None or skill.expires_on >= on_day:
            found[skill.user_id].add(skill.name.lower())
    return found


def missing_skills(job, user_id):
    if not user_id:
        return []
    company = db.session.get(Company, job.company_id)
    day = job_day(job, company)
    have = current_skills([user_id], day)[user_id]
    return [name for name in required_skills(job) if name.lower() not in have]


def job_day(job, company):
    if job.scheduled_start:
        return local_date(job.scheduled_start, ZoneInfo(company.timezone))
    return job.due_date or company_today(company)


def on_leave(user_ids, day):
    """Which of these technicians are away on that day."""
    rows = TimeOff.query.filter(TimeOff.user_id.in_(list(user_ids) or [0]), TimeOff.start_on <= day, TimeOff.end_on >= day).all()
    return {row.user_id for row in rows}


def busy_at(job, mechanic_id):
    """Another unfinished visit of theirs at a booked visit's time."""
    if not job.scheduled_start:
        return None
    end = job.scheduled_end or job.scheduled_start + DEFAULT_VISIT
    for other in Job.query.filter(Job.mechanic_id == mechanic_id, Job.id != job.id, Job.status.in_(UNFINISHED), Job.scheduled_start.isnot(None)).all():
        other_end = other.scheduled_end or other.scheduled_start + DEFAULT_VISIT
        if other.scheduled_start < end and other_end > job.scheduled_start:
            return other
    return None


def suggestions(job, now=None):
    """The company's technicians, best first, each with a score and short reasons."""
    now = now or utcnow()
    company = db.session.get(Company, job.company_id)
    day = job_day(job, company)
    needed = required_skills(job)
    people = User.query.filter_by(company_id=job.company_id, role="mechanic", removed_at=None).order_by(User.name).all()
    skills = current_skills([person.id for person in people], day)
    expired = {}
    for skill in TechnicianSkill.query.filter(TechnicianSkill.user_id.in_([p.id for p in people] or [0]), TechnicianSkill.expires_on < day).all():
        expired.setdefault(skill.user_id, set()).add(skill.name.lower())
    open_counts = dict(
        db.session.query(Job.mechanic_id, db.func.count(Job.id))
        .filter(Job.company_id == job.company_id, Job.status.in_(UNFINISHED), Job.id != job.id)
        .group_by(Job.mechanic_id)
        .all()
    )
    away = on_leave([person.id for person in people], day)
    clocked = {shift.user_id for shift in Shift.query.filter(Shift.company_id == job.company_id, Shift.clocked_out_at.is_(None)).all()}
    site = site_positions([job]).get(job.id)
    rows = []
    for person in people:
        missing = [name for name in needed if name.lower() not in skills[person.id]]
        reasons = []
        score = 0
        if needed and not missing:
            score += 100
            reasons.append(_("Has every skill needed"))
        elif missing:
            lapsed = [name for name in missing if name.lower() in expired.get(person.id, set())]
            reasons.append(_("Missing: {skills}", skills=", ".join(missing)))
            if lapsed:
                reasons.append(_("Expired: {skills}", skills=", ".join(lapsed)))
        if person.id in away:
            score -= 200
            reasons.append(_("Away that day"))
        clash = busy_at(job, person.id)
        if clash:
            score -= 60
            reasons.append(_("Busy then: {title}", title=clash.title))
        elif job.scheduled_start:
            score += 30
            reasons.append(_("Free at that time"))
        if person.id in clocked:
            score += 15
            reasons.append(_("Clocked in"))
        distance_km = None
        if site:
            here = where_now(company, person, company_today(company), now)
            if here:
                distance_km = round(metres_between(here, site) / 1000, 1)
                score += max(0, 30 - distance_km)
                reasons.append(_("{km} km away", km=distance_km))
        workload = open_counts.get(person.id, 0)
        score -= min(workload * 5, 40)
        reasons.append(_("1 open job") if workload == 1 else _("{count} open jobs", count=workload))
        rows.append(
            {
                "id": person.id,
                "name": person.name,
                "score": round(score, 1),
                "missing_skills": missing,
                "open_jobs": workload,
                "distance_km": distance_km,
                "clocked_in": person.id in clocked,
                "away": person.id in away,
                "reasons": reasons,
            }
        )
    # Missing a needed skill always ranks below having them all.
    rows.sort(key=lambda row: (row["away"], bool(row["missing_skills"]), -row["score"], row["name"]))
    return {"required_skills": needed, "technicians": rows}


def assignment_warning(job):
    """The warning a manager sees after assigning someone without every skill the job needs."""
    person = db.session.get(User, job.mechanic_id)
    company = db.session.get(Company, job.company_id)
    if job.mechanic_id in on_leave([job.mechanic_id], job_day(job, company)):
        return _("{name} is away on the day of this job.", name=person.name)
    missing = missing_skills(job, job.mechanic_id)
    if not missing:
        return None
    return _("{name} doesn't have every skill this job needs: {skills}.", name=person.name, skills=", ".join(missing))


def send_expiry_reminders(now=None):
    """The daily run: a certificate expiring within 30 days, or expired, tells the technician (in
    the app and by email) and the managers (in the app), once per expiry date."""
    now = now or utcnow()
    sent = 0
    for skill in TechnicianSkill.query.filter(TechnicianSkill.expires_on.isnot(None)).all():
        if skill.reminded_for == skill.expires_on:
            continue
        company = db.session.get(Company, skill.company_id)
        today = company_today(company)
        if skill.expires_on > today + timedelta(days=REMIND_DAYS):
            continue
        person = db.session.get(User, skill.user_id)
        if not person or person.removed_at:
            continue
        skill.reminded_for = skill.expires_on
        past = skill.expires_on < today
        title = N_("Certificate expired") if past else N_("Certificate expiring")
        mine = N_("Your {skill} expired on {date}. Renew it to keep getting jobs that need it.") if past else N_("Your {skill} expires on {date}. Renew it before then.")
        theirs = N_("{name}'s {skill} expired on {date}.") if past else N_("{name}'s {skill} expires on {date}.")
        with speaking(person.language):
            when = written_date(skill.expires_on)
            notify(person.id, title, mine, "skill", skill=skill.name, date=when)
            line = _(mine, skill=skill.name, date=when)
            send_email(person.email, _(title), f"{line}\n\n{app_link('/')}", layout(_(title), [line]), company_id=company.id, optional=True)
        for boss in User.query.filter_by(company_id=company.id, role="boss", removed_at=None).all():
            with speaking(boss.language):
                notify(boss.id, title, theirs, "skill", name=person.name, skill=skill.name, date=written_date(skill.expires_on))
        sent += 1
    return {"certificate_reminders": sent}
