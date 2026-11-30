"""Workflow automations (Business plan): "when this happens, do that", from fixed lists.

Triggers fire from the places the events happen (and the daily run, for overdue jobs and
tomorrow's visits). Each enabled rule for the trigger whose conditions match runs its action, and
every run is logged. Safety:

- no loops: anything an action does (assigning, changing a status) never fires rules again;
- once only: the daily triggers and "service due" run a rule once per job;
- a rate limit: at most AUTOMATION_HOURLY_LIMIT runs per company an hour, the rest are logged as
  skipped.

Messages can use placeholders: {job}, {customer}, {equipment}, {technician}, {status},
{due_date}, {company} and {app_link}. Nothing else in a message is read as code.
"""
import re
from datetime import timedelta

from flask import current_app, g
from sqlalchemy.exc import IntegrityError

from app import db
from app.models.automation import AutomationRule, AutomationRun
from app.models.company import Company
from app.models.customer import Customer
from app.models.job import Job
from app.models.machine import Machine
from app.models.user import User
from app.services.billing import has_feature
from app.services.email import app_link, layout, send_email
from app.services.notifications import notify
from app.utils.time import utcnow
from app.utils.validation import ValidationError
from app.i18n import N_, _, speaking

TRIGGERS = {
    "job_created": N_("A job is created"),
    "job_assigned": N_("A job is assigned"),
    "job_completed": N_("A job is completed"),
    "job_overdue": N_("A job is overdue"),
    "request_received": N_("A customer sends a request"),
    "service_due": N_("Planned maintenance comes due"),
    "low_rating": N_("A customer gives a low rating"),
    "visit_tomorrow": N_("A job is due or booked tomorrow"),
}
ACTIONS = {
    "email_customer": N_("Email the customer"),
    "email_staff": N_("Email staff"),
    "notify_role": N_("Notify in the app"),
    "assign_technician": N_("Assign a technician"),
    "change_status": N_("Change the status"),
}
RECIPIENTS = {"managers": N_("Managers"), "technician": N_("The job's technician")}
# Statuses an automation may move a job to (completing or starting needs a person).
STATUSES = ("Paused", "Cancelled")
CONDITIONS = ("job_type", "equipment_type", "priority", "customer_id")
ONCE_PER_JOB = ("job_overdue", "visit_tomorrow", "service_due")
OPEN = ("Pending", "Assigned", "Accepted", "In Progress", "Paused")
PLACEHOLDER = re.compile(r"\{(job|customer|equipment|technician|status|due_date|company|app_link)\}")

PRESETS = (
    {
        "preset": "report_on_completion",
        "name": N_("Send the report on completion"),
        "trigger": "job_completed",
        "action": "email_customer",
        "message": N_("{company} has completed {job}. Sign in to see the work done and download the service report: {app_link}"),
    },
    {
        "preset": "chase_overdue",
        "name": N_("Chase overdue jobs"),
        "trigger": "job_overdue",
        "action": "notify_role",
        "to": "managers",
        "message": N_("{job} is overdue (due {due_date}). Technician: {technician}."),
    },
    {
        "preset": "remind_before_visits",
        "name": N_("Remind before visits"),
        "trigger": "visit_tomorrow",
        "action": "email_staff",
        "to": "technician",
        "message": N_("Tomorrow: {job} for {customer} ({equipment})."),
    },
)


def ensure_presets(company_id):
    """The ready-made rules, in the company's language, switched off, added once. Two requests at
    the same moment can both try: the unique (company, preset) keeps one set, and the other
    request carries on with it."""
    if AutomationRule.query.filter(AutomationRule.company_id == company_id, AutomationRule.preset.isnot(None)).first():
        return
    company = db.session.get(Company, company_id)
    try:
        with db.session.begin_nested(), speaking(company.language if company else None):
            add_presets(company_id)
    except IntegrityError:
        pass


def add_presets(company_id):
    for preset in PRESETS:
        params = {"message": _(preset["message"])}
        if "to" in preset:
            params["to"] = preset["to"]
        db.session.add(
            AutomationRule(
                company_id=company_id,
                name=_(preset["name"]),
                trigger=preset["trigger"],
                action=preset["action"],
                params=params,
                conditions={},
                enabled=False,
                preset=preset["preset"],
            )
        )
    db.session.flush()


def facts(job=None, request=None):
    """What a rule can test and a message can say."""
    machine = db.session.get(Machine, (job or request).machine_id) if (job or request) and (job or request).machine_id else None
    customer_id = (job.customer_id if job else None) or (request.customer_id if request else None)
    customer = db.session.get(Customer, customer_id) if customer_id else None
    technician = db.session.get(User, job.mechanic_id) if job and job.mechanic_id else None
    company = db.session.get(Company, (job or request).company_id)
    return {
        "job_type": job.job_type if job else None,
        "equipment_type": machine.equipment_type if machine else None,
        "priority": job.priority if job else (request.priority if request else None),
        "customer_id": customer_id,
        "values": {
            "job": job.title if job else (request.subject if request else ""),
            "customer": customer.name if customer else "",
            "equipment": machine.name if machine else "",
            "technician": technician.name if technician else "",
            "status": job.status if job else (request.status if request else ""),
            "due_date": job.due_date.isoformat() if job and job.due_date else "",
            "company": company.name if company else "",
            "app_link": app_link("/"),
        },
        "customer": customer,
        "technician": technician,
    }


def matches(rule, known):
    for key in CONDITIONS:
        wanted = (rule.conditions or {}).get(key)
        if wanted in (None, ""):
            continue
        have = known.get(key)
        if key == "customer_id":
            if have != wanted:
                return False
        elif (have or "").lower() != str(wanted).lower():
            return False
    return True


def render(message, values):
    return PLACEHOLDER.sub(lambda match: str(values.get(match.group(1), "")), message or "")


def hourly_limit():
    return current_app.config.get("AUTOMATION_HOURLY_LIMIT", 200)


def fire(trigger, company_id, job=None, request=None):
    """Run the company's enabled rules for this trigger. Never fires from inside an action."""
    if g.get("automation_running") or not has_feature(company_id, "automations"):
        return 0
    rules = AutomationRule.query.filter_by(company_id=company_id, trigger=trigger, enabled=True).order_by(AutomationRule.id).all()
    if not rules:
        return 0
    db.session.flush()
    known = facts(job, request)
    ran = 0
    for rule in rules:
        if not matches(rule, known):
            continue
        if trigger in ONCE_PER_JOB and job and AutomationRun.query.filter_by(rule_id=rule.id, job_id=job.id, outcome="done").first():
            continue
        log = AutomationRun(company_id=company_id, rule_id=rule.id, trigger=trigger, job_id=job.id if job else None, request_id=request.id if request else None)
        recent = AutomationRun.query.filter(AutomationRun.company_id == company_id, AutomationRun.created_at >= utcnow() - timedelta(hours=1)).count()
        if recent >= hourly_limit():
            log.outcome, log.detail = "skipped", "Hourly limit reached"
            db.session.add(log)
            continue
        g.automation_running = True
        try:
            with db.session.begin_nested():
                log.detail = run_action(rule, job, request, known)
            log.outcome = "done"
            ran += 1
        except ValidationError as problem:
            log.outcome, log.detail = "failed", str(problem.message)[:300]
        finally:
            g.automation_running = False
        db.session.add(log)
    return ran


def staff_for(to, job, company_id):
    if to == "technician":
        return [db.session.get(User, job.mechanic_id)] if job and job.mechanic_id else []
    return User.query.filter_by(company_id=company_id, role="boss", removed_at=None).all()


def run_action(rule, job, request, known):
    """Do the rule's action; returns a short note for the log, or raises ValidationError."""
    params = rule.params or {}
    message = render(params.get("message"), known["values"])
    company_id = rule.company_id
    if rule.action == "email_customer":
        customer = known["customer"]
        people = User.query.filter_by(company_id=company_id, customer_id=customer.id, role="customer", removed_at=None).all() if customer else []
        addresses = {person.email: person.language for person in people}
        if customer and customer.email and customer.email not in addresses:
            addresses[customer.email] = None
        if not addresses:
            raise ValidationError("No customer email address")
        for address in addresses:
            send_email(address, rule.name, message, layout(rule.name, [message]), company_id=company_id)
        return f"Emailed {len(addresses)} customer address(es)"
    if rule.action == "email_staff":
        people = [person for person in staff_for(params.get("to"), job, company_id) if person]
        if not people:
            raise ValidationError("Nobody to email")
        for person in people:
            send_email(person.email, rule.name, message, layout(rule.name, [message]), company_id=company_id)
        return f"Emailed {len(people)} person(s)"
    if rule.action == "notify_role":
        people = [person for person in staff_for(params.get("to"), job, company_id) if person]
        if not people:
            raise ValidationError("Nobody to notify")
        for person in people:
            notify(person.id, N_("Automation"), N_("{rule}: {message}"), "automation", rule=rule.name, message=message)
        return f"Notified {len(people)} person(s)"
    if rule.action == "assign_technician":
        from app.routes.jobs import assign_mechanic

        if not job:
            raise ValidationError("No job to assign")
        if job.mechanic_id:
            return "Already assigned"
        assign_mechanic(job, params.get("mechanic_id"), None)
        return "Assigned"
    if rule.action == "change_status":
        from app.routes.jobs import TRANSITIONS, change_status

        target = params.get("status")
        if not job:
            raise ValidationError("No job")
        if target not in TRANSITIONS.get(job.status, set()):
            raise ValidationError(f"A {job.status} job can't move to {target}")
        change_status(job, None, target)
        return f"Moved to {target}"
    raise ValidationError("Unknown action")


def daily(now=None):
    """The daily run: overdue jobs, and jobs due or booked tomorrow (each rule once per job)."""
    from app.services.equipment import company_today
    from app.services.booking import local_date
    from zoneinfo import ZoneInfo

    now = now or utcnow()
    counts = {"overdue": 0, "tomorrow": 0}
    companies = {rule.company_id for rule in AutomationRule.query.filter(AutomationRule.enabled.is_(True), AutomationRule.trigger.in_(("job_overdue", "visit_tomorrow"))).all()}
    for company_id in companies:
        company = db.session.get(Company, company_id)
        if not company:
            continue
        today = company_today(company)
        zone = ZoneInfo(company.timezone)
        for job in Job.query.filter(Job.company_id == company_id, Job.status.in_(OPEN)).all():
            day = local_date(job.scheduled_start, zone) if job.scheduled_start else job.due_date
            if job.due_date and job.due_date < today:
                counts["overdue"] += fire("job_overdue", company_id, job=job)
            if day == today + timedelta(days=1):
                counts["tomorrow"] += fire("visit_tomorrow", company_id, job=job)
    return counts


def request_fired(service_request):
    return fire("request_received", service_request.company_id, request=service_request)


def rule_out(rule):
    return {
        "id": rule.id,
        "name": rule.name,
        "trigger": rule.trigger,
        "conditions": rule.conditions or {},
        "action": rule.action,
        "params": rule.params or {},
        "enabled": rule.enabled,
        "preset": rule.preset,
    }


def run_out(run, names):
    return {
        "id": run.id,
        "rule_id": run.rule_id,
        "rule": names.get(run.rule_id),
        "trigger": run.trigger,
        "job_id": run.job_id,
        "request_id": run.request_id,
        "outcome": run.outcome,
        "detail": run.detail,
        "created_at": run.created_at.isoformat(),
    }

