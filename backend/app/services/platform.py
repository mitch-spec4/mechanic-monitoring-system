"""What the platform's owners see: every company at a glance, and the means to suspend one.

Read-only except for suspending and reactivating, which never delete anything. Money here is the
list price of each company's plan (not what a provider paid out), in the plan currency (KES)."""
from datetime import timedelta

from sqlalchemy import func

from app import db
from app.models.billing import Payment, Subscription
from app.models.company import Company
from app.models.integrations import ApiKey
from app.models.security import AuditEvent
from app.models.sms import SmsMessage
from app.models.user import User
from app.services import billing
from app.services.plans import price_cents
from app.utils.time import utcnow

CURRENCY = "KES"


def monthly_cents(subscription):
    """The plan's price per month: a yearly plan's price spread over twelve months."""
    total = price_cents(subscription.plan, subscription.interval, subscription.extra_mechanics)
    return total // 12 if subscription.interval == "year" else total


def month_start(now):
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def company_rows(query, now=None):
    """One row per company, for the owners' list."""
    now = now or utcnow()
    since = month_start(now)
    rows = []
    for company in query:
        subscription = billing.subscription_for(company.id)
        state = billing.state(subscription, now) if subscription else "none"
        rows.append(
            {
                "id": company.id,
                "name": company.name,
                "created_at": company.created_at.isoformat() if getattr(company, "created_at", None) else None,
                "demo": company.is_demo,
                "suspended": company.suspended_at is not None,
                "suspended_reason": company.suspended_reason,
                "plan": subscription.plan if subscription else None,
                "plan_state": state,
                "users": User.query.filter_by(company_id=company.id, removed_at=None).count(),
                "storage_bytes": billing.storage_used(company.id),
                "texts_this_month": SmsMessage.query.filter(SmsMessage.company_id == company.id, SmsMessage.status == "sent", SmsMessage.created_at >= since).count(),
                "deletion_due": company.deletion_due_at.isoformat() if company.deletion_due_at else None,
            }
        )
    return rows


def overview(now=None):
    now = now or utcnow()
    since_month, week_ago, month_ago = month_start(now), now - timedelta(days=7), now - timedelta(days=30)
    companies = Company.query.all()
    real = [company for company in companies if not company.is_demo]
    states, mrr, cancelling = {}, 0, 0
    for company in real:
        subscription = billing.subscription_for(company.id)
        if not subscription:
            continue
        state = billing.state(subscription, now)
        states[state] = states.get(state, 0) + 1
        if state == "active":
            mrr += monthly_cents(subscription)
            if not subscription.auto_renew:
                cancelling += 1
    real_ids = [company.id for company in real]
    users = dict(db.session.query(User.role, func.count(User.id)).filter(User.company_id.in_(real_ids), User.removed_at.is_(None)).group_by(User.role).all()) if real_ids else {}
    events = dict(db.session.query(AuditEvent.action, func.count(AuditEvent.id)).filter(AuditEvent.created_at >= week_ago, AuditEvent.action.in_(("sign_in_failed", "account_locked"))).group_by(AuditEvent.action).all())
    return {
        "currency": CURRENCY,
        "companies": {
            "total": len(real),
            "demo": len(companies) - len(real),
            "suspended": sum(1 for company in real if company.suspended_at),
            "waiting_to_be_deleted": sum(1 for company in real if company.deletion_due_at),
            "by_plan_state": states,
        },
        "users": {"boss": users.get("boss", 0), "mechanic": users.get("mechanic", 0), "customer": users.get("customer", 0)},
        "money": {"monthly_recurring_cents": mrr, "cancelling": cancelling, "failed_payments_30_days": Payment.query.filter(Payment.status == "failed", Payment.failed_at >= month_ago).count()},
        "usage": {
            "storage_bytes": sum(billing.storage_used(company.id) for company in real),
            "texts_this_month": SmsMessage.query.filter(SmsMessage.status == "sent", SmsMessage.created_at >= since_month).count(),
            "active_api_keys": ApiKey.query.filter(ApiKey.revoked_at.is_(None)).count(),
        },
        "security_last_7_days": {"failed_sign_ins": events.get("sign_in_failed", 0), "accounts_locked": events.get("account_locked", 0)},
        # Not kept in the app: errors are in Sentry, hosting costs on Render and the other providers' dashboards.
        "not_tracked_here": ["application_errors", "infrastructure_costs", "database_size"],
    }
