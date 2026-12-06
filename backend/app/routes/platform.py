"""The platform owners' view: every company, usage, and suspending a company.

Only a manager flagged by the server command (`flask make-platform-admin EMAIL`) gets in. Being
a manager of a company, even an owner, gives no access here."""
from math import ceil

from flask import Blueprint, jsonify, request

from app import db
from app.i18n import N_, _
from app.models.company import Company
from datetime import timedelta

from app.services import audit, billing, platform
from app.services.plans import PLANS
from app.services.notifications import notify_bosses
from app.utils.auth import current_user, platform_admin
from app.utils.pages import MAX_PER_PAGE, PER_PAGE, searched
from app.utils.time import utcnow
from app.utils.validation import ValidationError, choice, integer, json_body, text

bp = Blueprint("platform", __name__)


@bp.get("/overview")
@platform_admin
def overview():
    return jsonify(overview=platform.overview())


@bp.get("/companies")
@platform_admin
def companies():
    """Companies, newest first, a page at a time (?page=, ?per_page=, ?q= to search by name)."""
    query = searched(Company.query, (Company.name,)).order_by(Company.id.desc())
    page = integer(request.args, "page", "Page", minimum=1) or 1
    per_page = integer(request.args, "per_page", "Per page", minimum=1, maximum=MAX_PER_PAGE) or PER_PAGE
    total = query.order_by(None).count()
    rows = query.limit(per_page).offset((page - 1) * per_page).all()
    return jsonify(companies=platform.company_rows(rows), page=page, per_page=per_page, total=total, pages=max(1, ceil(total / per_page)))


def target(company_id):
    company = db.session.get(Company, company_id)
    if not company:
        raise ValidationError(_("Not found"), 404)
    return company


@bp.post("/companies/<int:company_id>/suspend")
@platform_admin
def suspend(company_id):
    admin = current_user()
    company = target(company_id)
    if company.id == admin.company_id:
        raise ValidationError(_("You can't suspend your own company."), 409)
    if company.suspended_at:
        raise ValidationError(_("This company is already suspended."), 409)
    company.suspended_at = utcnow()
    company.suspended_reason = text(json_body(), "reason", N_("Reason"), required=True, max_length=300)
    audit.record("company_suspended", company_id=company.id, user=admin, detail=company.suspended_reason)
    db.session.commit()
    return jsonify(company=platform.company_rows([company])[0])


@bp.post("/companies/<int:company_id>/plan")
@platform_admin
def set_plan(company_id):
    """Move a company to another plan, change its extra technicians, or give it more trial days. A
    smaller plan must still hold the team and the files, as when the company chooses it itself."""
    admin = current_user()
    company = target(company_id)
    data = json_body()
    plan = choice(data, "plan", tuple(PLANS), "Plan")
    extra = integer(data, "extra_mechanics", "Extra technicians", minimum=0, maximum=1000)
    days = integer(data, "trial_days", "Trial days", minimum=1, maximum=365)
    if plan is None and extra is None and days is None:
        raise ValidationError(_("Choose a plan, extra technicians or trial days"))
    subscription = billing.subscription_for(company.id) or billing.start_trial(company.id, plan or "starter")
    new_plan = plan or subscription.plan
    new_extra = subscription.extra_mechanics or 0 if extra is None else extra
    billing.check_plan_fits(company.id, new_plan, new_extra)
    subscription.plan, subscription.extra_mechanics = new_plan, new_extra
    if days:
        # More trial days start from today, or from the trial's end if that is still ahead; a paid plan isn't turned back into a trial.
        if subscription.status != "trialing" and billing.state(subscription) == "active":
            raise ValidationError(_("This company has a paid plan: change its plan instead."), 409)
        subscription.status = "trialing"
        subscription.trial_ends_at = max(utcnow(), subscription.trial_ends_at or utcnow()) + timedelta(days=days)
    audit.record("plan_changed", company_id=company.id, user=admin, detail=f"{new_plan} +{new_extra}" + (f" trial +{days}d" if days else ""))
    db.session.commit()
    return jsonify(company=platform.company_rows([company])[0])


@bp.post("/companies/<int:company_id>/reactivate")
@platform_admin
def reactivate(company_id):
    admin = current_user()
    company = target(company_id)
    if not company.suspended_at:
        raise ValidationError(_("This company isn't suspended."), 409)
    company.suspended_at = None
    company.suspended_reason = None
    audit.record("company_reactivated", company_id=company.id, user=admin)
    notify_bosses(company.id, N_("Account active again"), N_("Your company's account is active again."))
    db.session.commit()
    return jsonify(company=platform.company_rows([company])[0])
