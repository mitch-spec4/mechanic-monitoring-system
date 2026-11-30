"""Downtime, failure codes and reliability numbers (Business plan).

Failure codes: each company has a list of problems, causes and actions, started from a starter
list in the company's language the first time it's needed, and edited by managers. A job's
worksheet records one of each.

Downtime: a piece of equipment is down from `started_at` until `ended_at` (open while it's down);
at most one open period per machine. Each period counts as one failure.

The report, for a range of days on the company's clock:
- downtime hours: the part of every period inside the range (an open period runs to now);
- failures: periods that started in the range;
- mean time to repair (MTTR): the average length of those periods that have ended;
- mean time between failures (MTBF): hours up in the range divided by failures;
- per equipment type, the top failing equipment, and the most common causes and problems on jobs
  completed in the range.
"""
from collections import Counter
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError

from app import db
from app.models.company import Company
from app.models.customer import Customer
from app.models.job import Job
from app.models.machine import Machine
from app.models.reliability import Downtime, FailureCode
from app.models.worksheet import JobEvent
from app.utils.time import utcnow
from app.i18n import N_, _, speaking

KINDS = ("problem", "cause", "action")
STARTER_CODES = {
    "problem": (
        N_("Won't start"),
        N_("Overheating"),
        N_("Leak"),
        N_("Noise or vibration"),
        N_("Electrical fault"),
        N_("Low output or pressure"),
        N_("Broken or damaged part"),
    ),
    "cause": (
        N_("Wear and tear"),
        N_("Missed maintenance"),
        N_("Operator error"),
        N_("Contamination (dirt, water, wrong fluid)"),
        N_("Power supply problem"),
        N_("Faulty part"),
        N_("Not known"),
    ),
    "action": (
        N_("Replaced a part"),
        N_("Repaired"),
        N_("Adjusted or calibrated"),
        N_("Cleaned"),
        N_("Lubricated"),
        N_("Reset or restarted"),
        N_("Tightened"),
    ),
}
TOP = 10
OTHER_TYPE = N_("Other equipment")


def ensure_codes(company_id):
    """The company's codes, starting it with the starter list (in its language) the first time."""
    if FailureCode.query.filter_by(company_id=company_id).first():
        return
    company = db.session.get(Company, company_id)
    # Two requests at the same moment can both try: the unique (company, kind, label) keeps one
    # list, and the other request carries on with it.
    try:
        with db.session.begin_nested(), speaking(company.language if company else None):
            for kind, labels in STARTER_CODES.items():
                for position, label in enumerate(labels):
                    db.session.add(FailureCode(company_id=company_id, kind=kind, label=_(label), position=position))
            db.session.flush()
    except IntegrityError:
        pass


def code_out(code):
    return {"id": code.id, "kind": code.kind, "label": code.label, "active": code.active, "position": code.position}


def codes_out(company_id):
    codes = FailureCode.query.filter_by(company_id=company_id).order_by(FailureCode.kind, FailureCode.position, FailureCode.id).all()
    return {kind: [code_out(code) for code in codes if code.kind == kind] for kind in KINDS}


def job_failure(job):
    """{problem, cause, action}: each {id, label} or None."""
    ids = {"problem": job.failure_problem_id, "cause": job.failure_cause_id, "action": job.failure_action_id}
    codes = {code.id: code for code in FailureCode.query.filter(FailureCode.id.in_([i for i in ids.values() if i] or [0])).all()}
    return {kind: ({"id": codes[i].id, "label": codes[i].label} if i in codes else None) for kind, i in ids.items()}


def open_downtime(machine_id):
    return Downtime.query.filter_by(machine_id=machine_id, ended_at=None).first()


def hours(seconds):
    return round(seconds / 3600, 1)


def downtime_out(period, names=None):
    names = names or {}
    end = period.ended_at or utcnow()
    return {
        "id": period.id,
        "machine_id": period.machine_id,
        "job_id": period.job_id,
        "started_at": period.started_at.isoformat(),
        "ended_at": period.ended_at.isoformat() if period.ended_at else None,
        "hours": hours(max((end - period.started_at).total_seconds(), 0)),
        "note": period.note,
        "recorded_by": names.get(period.recorded_by),
        "ended_by": names.get(period.ended_by),
    }


def range_bounds(company, start, end):
    """The UTC moments a range of the company's days runs between."""
    zone = ZoneInfo(company.timezone)

    def utc(day):
        return datetime.combine(day, time.min, zone).astimezone(timezone.utc).replace(tzinfo=None)

    return utc(start), utc(end + timedelta(days=1))


def report(company, start, end, now=None):
    now = now or utcnow()
    since, until = range_bounds(company, start, end)
    until_now = min(until, now)
    span = max((until_now - since).total_seconds(), 0)
    machines = {machine.id: machine for machine in Machine.query.filter_by(company_id=company.id).all()}
    periods = Downtime.query.filter(
        Downtime.company_id == company.id,
        Downtime.started_at < until,
        db.or_(Downtime.ended_at.is_(None), Downtime.ended_at > since),
    ).all()

    rows = {}
    for period in periods:
        row = rows.setdefault(period.machine_id, {"down_seconds": 0.0, "failures": 0, "repair_seconds": 0.0, "repairs": 0})
        overlap = (min(period.ended_at or now, until_now) - max(period.started_at, since)).total_seconds()
        row["down_seconds"] += max(overlap, 0)
        if since <= period.started_at < until:
            row["failures"] += 1
            if period.ended_at:
                row["repair_seconds"] += (period.ended_at - period.started_at).total_seconds()
                row["repairs"] += 1

    customers = {c.id: c.name for c in Customer.query.filter(Customer.id.in_({m.customer_id for m in machines.values()} or {0})).all()}

    def numbers(row, machine_count=1):
        up = max(span * machine_count - row["down_seconds"], 0)
        return {
            "downtime_hours": hours(row["down_seconds"]),
            "failures": row["failures"],
            "mttr_hours": hours(row["repair_seconds"] / row["repairs"]) if row["repairs"] else None,
            "mtbf_hours": hours(up / row["failures"]) if row["failures"] else None,
        }

    equipment = []
    for machine_id, row in rows.items():
        machine = machines.get(machine_id)
        if not machine:
            continue
        equipment.append(
            {
                "id": machine.id,
                "name": machine.name,
                "equipment_type": machine.equipment_type,
                "customer": customers.get(machine.customer_id),
                **numbers(row),
            }
        )
    equipment.sort(key=lambda item: (-item["failures"], -item["downtime_hours"], item["name"]))

    # Per equipment type: every machine of that type counts towards the time it could have run.
    by_type = {}
    for machine in machines.values():
        key = machine.equipment_type or ""
        group = by_type.setdefault(key, {"machines": 0, "down_seconds": 0.0, "failures": 0, "repair_seconds": 0.0, "repairs": 0})
        group["machines"] += 1
        for field in ("down_seconds", "failures", "repair_seconds", "repairs"):
            group[field] += rows.get(machine.id, {}).get(field, 0)
    types = [
        {"equipment_type": key or _(OTHER_TYPE), "machines": group["machines"], **numbers(group, group["machines"])}
        for key, group in by_type.items()
        if group["failures"] or group["down_seconds"]
    ]
    types.sort(key=lambda item: (-item["failures"], item["equipment_type"]))

    # Jobs completed in the range: one query for their completion events.
    completed_ids = db.select(JobEvent.job_id).where(JobEvent.to_status == "Completed", JobEvent.created_at >= since, JobEvent.created_at < until)
    completed = Job.query.filter(Job.company_id == company.id, Job.status == "Completed", Job.id.in_(completed_ids)).all()
    labels = {code.id: code.label for code in FailureCode.query.filter_by(company_id=company.id).all()}
    causes = Counter(labels[job.failure_cause_id] for job in completed if job.failure_cause_id in labels)
    problems = Counter(labels[job.failure_problem_id] for job in completed if job.failure_problem_id in labels)
    totals = {"down_seconds": sum(r["down_seconds"] for r in rows.values()), "failures": sum(r["failures"] for r in rows.values())}
    totals.update(repair_seconds=sum(r["repair_seconds"] for r in rows.values()), repairs=sum(r["repairs"] for r in rows.values()))
    return {
        "range": {"start": start.isoformat(), "end": end.isoformat()},
        "totals": {"machines": len(machines), **numbers(totals, max(len(machines), 1))},
        "equipment": equipment,
        "top_failing": [item for item in equipment if item["failures"]][:TOP],
        "by_type": types,
        "causes": [{"label": label, "count": count} for label, count in causes.most_common(TOP)],
        "problems": [{"label": label, "count": count} for label, count in problems.most_common(TOP)],
        "coded_jobs": sum(1 for job in completed if job.failure_cause_id or job.failure_problem_id),
    }

