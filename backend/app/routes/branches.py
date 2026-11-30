"""Branches (Business plan): owners manage them and move people and records between them;
branch managers see their own."""
from datetime import timedelta

from flask import Blueprint, jsonify, request

from app import db
from app.models.branch import Branch
from app.models.company import Company
from app.models.customer import Customer
from app.models.job import Job
from app.models.location import Shift
from app.models.machine import Machine
from app.models.review import Review
from app.models.user import User
from app.services.billing import require_feature
from app.services.branches import ensure_default_branch, in_branch, is_owner, Scope
from app.services.equipment import company_today
from app.services.reliability import range_bounds
from app.utils.auth import current_user, roles
from app.utils.validation import ValidationError, choice, integer, iso_date, json_body, text
from app.i18n import _

bp = Blueprint("branches", __name__)
MAX_BRANCHES = 50
KINDS = ("technician", "manager", "customer", "equipment", "job")


def owner():
    user = current_user()
    require_feature(user.company_id, "branches")
    if not is_owner(user):
        raise ValidationError(_("Only an owner can change this: it applies to every branch."), 403)
    return user


def unscoped(query):
    return query.execution_options(skip_branch_scope=True)


def branches_out(company_id, only=None):
    branches = unscoped(Branch.query.filter_by(company_id=company_id)).order_by(Branch.is_default.desc(), Branch.name).all()
    out = []
    for branch in branches:
        if only and branch.id != only:
            continue
        scope = Scope(branch.id, branch.is_default)

        def count(model, *extra):
            return unscoped(model.query.filter(model.company_id == company_id, in_branch(model.branch_id, scope), *extra)).count()

        out.append(
            {
                "id": branch.id,
                "name": branch.name,
                "address": branch.address,
                "is_default": branch.is_default,
                "technicians": count(User, User.role == "mechanic", User.removed_at.is_(None)),
                "managers": unscoped(User.query.filter_by(company_id=company_id, role="boss", branch_id=branch.id, removed_at=None)).count(),
                "customers": count(Customer),
                "equipment": count(Machine),
                "open_jobs": count(Job, Job.status.notin_(("Completed", "Cancelled"))),
            }
        )
    return out


@bp.get("")
@roles("boss")
def list_branches():
    """Owners: every branch (the default one is made the first time); a branch manager: theirs."""
    user = current_user()
    require_feature(user.company_id, "branches")
    if is_owner(user):
        ensure_default_branch(user.company_id)
        db.session.commit()
    return jsonify(branches=branches_out(user.company_id, only=user.branch_id), owner=is_owner(user), my_branch_id=user.branch_id)


@bp.post("")
@roles("boss")
def add_branch():
    user = owner()
    ensure_default_branch(user.company_id)
    data = json_body()
    name = text(data, "name", "Name", required=True, max_length=100)
    if unscoped(Branch.query.filter(Branch.company_id == user.company_id, db.func.lower(Branch.name) == name.lower())).first():
        raise ValidationError(_("{label} is already on the list", label=name), 409)
    if unscoped(Branch.query.filter_by(company_id=user.company_id)).count() >= MAX_BRANCHES:
        raise ValidationError(_("A company can have at most {count} branches", count=MAX_BRANCHES))
    db.session.add(Branch(company_id=user.company_id, name=name, address=text(data, "address", "Address", max_length=200)))
    db.session.commit()
    return jsonify(branches=branches_out(user.company_id)), 201


@bp.patch("/<int:bid>")
@roles("boss")
def update_branch(bid):
    user = owner()
    branch = unscoped(Branch.query.filter_by(id=bid, company_id=user.company_id)).first_or_404()
    data = json_body()
    if "name" in data:
        name = text(data, "name", "Name", required=True, max_length=100)
        if unscoped(Branch.query.filter(Branch.company_id == user.company_id, Branch.id != branch.id, db.func.lower(Branch.name) == name.lower())).first():
            raise ValidationError(_("{label} is already on the list", label=name), 409)
        branch.name = name
    if "address" in data:
        branch.address = text(data, "address", "Address", max_length=200)
    db.session.commit()
    return jsonify(branches=branches_out(user.company_id))


@bp.delete("/<int:bid>")
@roles("boss")
def delete_branch(bid):
    """Only an empty branch, and never the default one."""
    user = owner()
    branch = unscoped(Branch.query.filter_by(id=bid, company_id=user.company_id)).first_or_404()
    if branch.is_default:
        raise ValidationError(_("The default branch can't be deleted."), 409)
    used = any(unscoped(model.query.filter_by(branch_id=branch.id)).first() for model in (Job, Machine, Customer, User))
    if used:
        raise ValidationError(_("Move this branch's people and records to another branch first."), 409)
    db.session.delete(branch)
    db.session.commit()
    return jsonify(branches=branches_out(user.company_id))


@bp.post("/<int:bid>/assign")
@roles("boss")
def assign(bid):
    """{kind, id}: move a technician, a manager (making them its branch manager), a customer (with
    their equipment and unfinished jobs), a piece of equipment or a job into this branch.
    {kind: "manager", id, branch: null} makes a manager an owner again (POST to any branch)."""
    user = owner()
    branch = unscoped(Branch.query.filter_by(id=bid, company_id=user.company_id)).first_or_404()
    data = json_body()
    kind = choice(data, "kind", KINDS, "Kind")
    record_id = integer(data, "id", "Record", required=True)
    if not kind:
        raise ValidationError(_("{label} is required", label=_("Kind")))
    company_id = user.company_id
    if kind in ("technician", "manager"):
        person = unscoped(User.query.filter_by(id=record_id, company_id=company_id, role="mechanic" if kind == "technician" else "boss", removed_at=None)).first()
        if not person:
            raise ValidationError(_("Person not found"), 404)
        if kind == "manager" and data.get("owner") is True:
            person.branch_id = None
        else:
            if kind == "manager":
                owners = unscoped(User.query.filter_by(company_id=company_id, role="boss", branch_id=None, removed_at=None)).count()
                if person.branch_id is None and owners <= 1:
                    raise ValidationError(_("Keep at least one owner, who sees every branch."), 409)
            # Their very next request sees this branch only (the scope is read on every request).
            person.branch_id = branch.id
    elif kind == "customer":
        customer = unscoped(Customer.query.filter_by(id=record_id, company_id=company_id)).first()
        if not customer:
            raise ValidationError(_("Customer not found"), 404)
        customer.branch_id = branch.id
        unscoped(Machine.query.filter_by(customer_id=customer.id)).update({"branch_id": branch.id})
        unscoped(Job.query.filter(Job.customer_id == customer.id, Job.status.notin_(("Completed", "Cancelled")))).update({"branch_id": branch.id}, synchronize_session=False)
    elif kind == "equipment":
        machine = unscoped(Machine.query.filter_by(id=record_id, company_id=company_id)).first()
        if not machine:
            raise ValidationError(_("Equipment not found"), 404)
        machine.branch_id = branch.id
    else:
        job = unscoped(Job.query.filter_by(id=record_id, company_id=company_id)).first()
        if not job:
            raise ValidationError(_("Job not found"), 404)
        job.branch_id = branch.id
    db.session.commit()
    return jsonify(branches=branches_out(company_id))


@bp.get("/compare")
@roles("boss")
def compare():
    """Owners: each branch side by side for a range of days (?start=&end=, default the last 30)."""
    user = owner()
    company = db.session.get(Company, user.company_id)
    today = company_today(company)
    end = iso_date(request.args, "end", "To") or today
    start = iso_date(request.args, "start", "From") or end - timedelta(days=29)
    if start > end:
        raise ValidationError(_("The start date must be on or before the end date."))
    since, until = range_bounds(company, start, end)
    from app.models.worksheet import JobEvent

    completed_ids = db.select(JobEvent.job_id).where(JobEvent.to_status == "Completed", JobEvent.created_at >= since, JobEvent.created_at < until)
    rows = []
    for branch in unscoped(Branch.query.filter_by(company_id=user.company_id)).order_by(Branch.is_default.desc(), Branch.name).all():
        scope = Scope(branch.id, branch.is_default)
        jobs = unscoped(Job.query.filter(Job.company_id == user.company_id, in_branch(Job.branch_id, scope)))
        mechanics = [p.id for p in unscoped(User.query.filter(User.company_id == user.company_id, User.role == "mechanic", User.removed_at.is_(None), in_branch(User.branch_id, scope))).all()]
        machine_ids = db.select(Machine.id).where(Machine.company_id == user.company_id, in_branch(Machine.branch_id, scope))
        rating = unscoped(Review.query.filter(Review.company_id == user.company_id, Review.machine_id.in_(machine_ids))).with_entities(db.func.avg(Review.rating), db.func.count(Review.id)).one()
        shifts = unscoped(Shift.query.filter(Shift.user_id.in_(mechanics or [0]), Shift.clocked_in_at < until, db.or_(Shift.clocked_out_at.is_(None), Shift.clocked_out_at > since))).all()
        hours = sum((min(s.clocked_out_at or until, until) - max(s.clocked_in_at, since)).total_seconds() for s in shifts) / 3600
        rows.append(
            {
                "id": branch.id,
                "name": branch.name,
                "technicians": len(mechanics),
                "jobs_created": jobs.filter(Job.created_at >= since, Job.created_at < until).count(),
                "jobs_completed": jobs.filter(Job.id.in_(completed_ids)).count(),
                "open_jobs": jobs.filter(Job.status.notin_(("Completed", "Cancelled"))).count(),
                "hours_clocked": round(max(hours, 0), 1),
                "rating": round(float(rating[0]), 1) if rating[1] else None,
                "reviews": rating[1],
            }
        )
    return jsonify(range={"start": start.isoformat(), "end": end.isoformat()}, branches=rows)
