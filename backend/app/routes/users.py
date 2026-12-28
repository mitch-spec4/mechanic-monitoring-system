import secrets
from datetime import timedelta

from flask import Blueprint, jsonify
from sqlalchemy.exc import IntegrityError

from app import db
from app.models.company import Company
from app.models.job import Job
from app.models.security import AuditEvent, PasswordReset
from app.models.user import User
from app.models.location import Shift
from app.routes.auth import hash_code, user_payload
from app.services import audit, two_factor
from app.services.notifications import notify_bosses
from app.services.accounts import forget_sign_in, send_verification
from app.services.billing import require_feature
from app.i18n import LANGUAGES
from app.utils.auth import current_user, limited, roles
from app.utils.time import utcnow
from app.utils.validation import ValidationError, choice, json_body, money, text
from app.utils.validation import email as read_email
from app.i18n import N_, _

bp = Blueprint("users", __name__)
RESET_CODE_HOURS = 24


def out(user):
    return {"id": user.id, "name": user.name, "email": user.email, "role": user.role, "two_factor_enabled": user.totp_enabled_at is not None, "branch_id": user.branch_id}


@bp.get("")
@roles("boss")
def list_users():
    users = User.query.filter_by(company_id=current_user().company_id, removed_at=None).order_by(User.name).all()
    return jsonify(users=[out(user) for user in users])


@bp.get("/mechanics")
@roles("boss")
def mechanics():
    users = User.query.filter_by(company_id=current_user().company_id, role="mechanic", removed_at=None).order_by(User.name).all()
    return jsonify(
        mechanics=[
            {
                "id": user.id,
                "name": user.name,
                "email": user.email,
                "two_factor_enabled": user.totp_enabled_at is not None,
                "pay_rate_cents": user.pay_rate_cents,
                "branch_id": user.branch_id,
            }
            for user in users
        ]
    )


@bp.get("/colleagues")
@roles("boss", "mechanic")
def colleagues():
    """Managers and technicians to @mention in a note: names and roles only."""
    user = current_user()
    people = (
        User.query.filter(User.company_id == user.company_id, User.role.in_(("boss", "mechanic")), User.removed_at.is_(None), User.id != user.id)
        .order_by(User.name)
        .all()
    )
    return jsonify(colleagues=[{"id": person.id, "name": person.name, "role": person.role} for person in people])


@bp.get("/me")
@roles("boss", "mechanic", "customer", before_two_factor=True)
def me():
    return jsonify(user=user_payload(current_user()))


@bp.patch("/me")
@roles("boss", "mechanic", "customer", before_two_factor=True)
def update_me():
    """Each person picks the language they read the app, emails and notifications in, and whether optional emails (reminders, chat messages) come at all."""
    user = current_user()
    data = json_body()
    user.language = choice(data, "language", tuple(LANGUAGES), "Language", default=user.language)
    if "email_notices" in data:
        if not isinstance(data["email_notices"], bool):
            raise ValidationError(_("{label} must be true or false", label=_("Email notices")))
        user.email_notices = data["email_notices"]
    db.session.commit()
    return jsonify(user=user_payload(user))


def rows(model, column, user_id):
    """Every row of a table that is about one person, as plain values."""
    found = model.query.filter(getattr(model, column) == user_id).order_by(model.id).limit(50000)
    return [{c.name: (v.isoformat() if hasattr(v, "isoformat") else v) for c in model.__table__.columns for v in [getattr(row, c.name)]} for row in found]


@bp.get("/me/export")
@roles("boss", "mechanic", "customer")
@limited("own-export", "EXPORT_RATE_LIMIT")
def export_me():
    """A person's own data, to keep or take elsewhere: their account, and what the app recorded
    about them (shifts and locations, time off, work, history, messages, notifications, the
    activity log). The company's records (jobs, customers, equipment) are the company's to export."""
    from app.models.location import LocationPoint
    from app.models.notification import Notification
    from app.models.request import CustomerMessage
    from app.models.timeoff import TimeOff
    from app.models.worksheet import JobEvent, WorkEntry

    user = current_user()
    account = {key: user_payload(user)[key] for key in ("id", "name", "email", "role", "language", "email_notices", "two_factor_enabled")}
    data = {
        "account": account,
        "shifts": rows(Shift, "user_id", user.id),
        "location_points": rows(LocationPoint, "user_id", user.id),
        "time_off": rows(TimeOff, "user_id", user.id),
        "work_entries": rows(WorkEntry, "mechanic_id", user.id),
        "job_history": rows(JobEvent, "user_id", user.id),
        "messages_sent": rows(CustomerMessage, "sender_id", user.id),
        "notifications": rows(Notification, "user_id", user.id),
        "activity_log": rows(AuditEvent, "user_id", user.id),
    }
    audit.record("own_data_exported", user=user)
    db.session.commit()
    response = jsonify(data)
    response.headers["Content-Disposition"] = "attachment; filename=my-mechanicpro-data.json"
    return response


@bp.post("/me/deletion-request")
@roles("mechanic", "customer")
@limited("deletion-ask", "EXPORT_RATE_LIMIT")
def ask_for_deletion():
    """A technician or a customer's contact asks for their account and data to be deleted. The
    company's managers are told and decide (they remove the person under Team or Customers);
    the request is kept in the activity log."""
    user = current_user()
    notify_bosses(user.company_id, N_("Account deletion asked"), N_("{name} asked for their account and personal data to be deleted. Remove them under Team or Customers, or reply to them."), "warning", name=user.name)
    audit.record("deletion_asked", user=user)
    db.session.commit()
    return jsonify(message=_("Your request was sent to the company's managers."))


SEVERITIES = ("blocker", "major", "minor", "suggestion")


@bp.post("/me/problem-report")
@roles("boss", "mechanic", "customer")
@limited("problem-report", "EXPORT_RATE_LIMIT")
def report_problem():
    """Anyone signed in reports a problem or suggestion from Settings, without GitHub: it goes to
    the support inbox (SUPPORT_EMAIL, when set) and always into the company's activity log."""
    from flask import current_app
    from app.services.email import send_email

    to = current_app.config.get("SUPPORT_EMAIL")
    user = current_user()
    company = db.session.get(Company, user.company_id)
    data = json_body()
    report = {
        "feature": text(data, "feature", "Feature or page", required=True, max_length=120),
        "severity": choice(data, "severity", SEVERITIES, "Severity", default="minor"),
        "actual": text(data, "actual", "What happened", required=True, max_length=2000),
        "steps": text(data, "steps", "Steps to repeat it", max_length=2000) or "",
        "expected": text(data, "expected", "What you expected", max_length=1000) or "",
        "page": text(data, "page", "Page", max_length=200) or "",
    }
    lines = [f"{label}: {value}" for label, value in (
        ("Date (UTC)", utcnow().strftime("%Y-%m-%d %H:%M")), ("Company", company.name if company else "-"),
        ("From", f"{user.name} <{user.email}> ({user.role})"), ("Severity", report["severity"]), ("Feature or page", report["feature"]),
        ("Page address", report["page"]), ("What happened", report["actual"]), ("Steps to repeat it", report["steps"]), ("What they expected", report["expected"]),
    )]
    lines.append("Reply to the reporter for a screenshot if it would help.")
    if to:
        send_email(to, f"[MechanicPro problem] {report['severity']}: {report['feature']}", "\n".join(lines), company_id=user.company_id)
    audit.record("problem_reported", user=user, detail=f"{report['severity']}: {report['feature']}: {report['actual']}")
    db.session.commit()
    if not to:
        return jsonify(message=_("Thanks. Your report is saved in the company's activity log; support email isn't set up yet."))
    return jsonify(message=_("Thanks. Your report was sent to support."))


@bp.patch("/<int:uid>")
@roles("boss")
def update_user(uid):
    user = User.query.filter_by(id=uid, company_id=current_user().company_id, removed_at=None).first_or_404()
    data = json_body()
    if "name" in data:
        user.name = text(data, "name", "Name", required=True, max_length=120)
    changed_email = False
    if "email" in data:
        email = read_email(data)
        if User.query.filter(User.email == email, User.id != uid).first():
            raise ValidationError(_("That email address cannot be used"), 409)
        if email != user.email:
            # The new address isn't proven until its owner opens a link sent to it.
            user.email, user.email_verified_at, changed_email = email, None, True
    if "pay_rate" in data:
        # What an hour of a technician's time costs the company: for job costing.
        require_feature(user.company_id, "costing")
        if user.role != "mechanic":
            raise ValidationError(_("Only technicians have a pay rate."))
        user.pay_rate_cents = money(data, "pay_rate", N_("Pay rate per hour"))
    db.session.commit()
    if changed_email and user.role == "boss":
        send_verification(user)
    return jsonify(ok=True, user=out(user))


@bp.post("/<int:uid>/reset-code")
@roles("boss")
def issue_reset_code(uid):
    """Give a team member a one-time code to set a new password (until email delivery exists)."""
    manager = current_user()
    if uid == manager.id:
        return jsonify(error=_("Use Change password in Settings for your own account")), 400
    user = User.query.filter_by(id=uid, company_id=manager.company_id, removed_at=None).first_or_404()
    PasswordReset.query.filter_by(user_id=user.id, used=False).update({"used": True})
    code = "RS-" + secrets.token_hex(5).upper()
    reset = PasswordReset(
        user_id=user.id,
        code_hash=hash_code(code),
        created_by=manager.id,
        expires_at=utcnow() + timedelta(hours=RESET_CODE_HOURS),
    )
    db.session.add(reset)
    db.session.commit()
    return jsonify(code=code, email=user.email, name=user.name, expires_at=reset.expires_at.isoformat()), 201


@bp.post("/<int:uid>/reset-two-factor")
@roles("boss")
def reset_two_factor(uid):
    """For someone who lost their phone and backup codes: they're signed out and set up two-step
    sign-in again at their next sign-in."""
    manager = current_user()
    if uid == manager.id:
        return jsonify(error=_("Use your backup codes, or ask another manager, to reset your own two-step sign-in.")), 400
    user = User.query.filter_by(id=uid, company_id=manager.company_id, removed_at=None).first_or_404()
    two_factor.disable(user)
    user.token_version = (user.token_version or 0) + 1
    audit.record("two_factor_reset", user=manager, detail=user.email)
    db.session.commit()
    return jsonify(ok=True)


@bp.delete("/<int:uid>")
@roles("boss")
def delete_user(uid):
    """Remove someone from the company. Without work in the history they're deleted; otherwise
    their access ends and their account is kept, so jobs, shifts, payments, messages and forms
    still name them. Either way they're signed out everywhere and left out of every list."""
    manager = current_user()
    if uid == manager.id:
        return jsonify(error=_("You cannot delete your own account")), 400
    user = User.query.filter_by(id=uid, company_id=manager.company_id, removed_at=None).first_or_404()
    open_jobs = Job.query.filter(Job.mechanic_id == user.id, Job.status.notin_(("Completed", "Cancelled"))).count()
    if open_jobs:
        return jsonify(error=_("Reassign {name}'s open jobs first ({count}).", name=user.name, count=open_jobs)), 409
    leave_open_crews(user)
    # Their skills, certificates and days away (which can say they were sick) go with them.
    from app.models.skills import TechnicianSkill
    from app.models.timeoff import TimeOff

    TechnicianSkill.query.filter_by(user_id=user.id).delete()
    TimeOff.query.filter_by(user_id=user.id).delete()
    email = user.email
    try:
        with db.session.begin_nested():
            forget_sign_in(user)
            # The activity log keeps their name, not a link to an account that no longer exists.
            AuditEvent.query.filter_by(user_id=user.id).update({"user_id": None})
            db.session.delete(user)
            db.session.flush()
        kept = False
    except IntegrityError:
        # Their work is in the history: end their access and keep the account.
        remove_access(user)
        kept = True
    audit.record("member_removed", user=manager, detail=email)
    db.session.commit()
    return jsonify(ok=True, kept=kept)


def remove_access(user):
    """Someone whose work is in the history: they can't sign in again (no password, no email
    that resets one, every session ended) and are left out of lists, but stay named in it."""
    forget_sign_in(user)
    shift = Shift.query.filter_by(user_id=user.id, clocked_out_at=None).first()
    if shift:
        shift.clocked_out_at = utcnow()
    user.removed_at = utcnow()
    user.set_password(secrets.token_urlsafe(32))  # also ends every session (token_version)
    # Frees the address for a new invitation; the activity log keeps the old one.
    user.email = f"removed-{user.id}@removed.invalid"


def leave_open_crews(user):
    """Someone leaving comes off the crews of unfinished jobs; their time stays on the worksheets."""
    from app.models.crew import JobCrewMember
    from app.services.worksheet import record_event, stop_timer

    rows = (
        JobCrewMember.query.join(Job, Job.id == JobCrewMember.job_id)
        .filter(JobCrewMember.user_id == user.id, Job.status.notin_(("Completed", "Cancelled")))
        .all()
    )
    for row in rows:
        job = db.session.get(Job, row.job_id)
        stop_timer(job, user.id)
        record_event(job, current_user(), "crew_removed", note=user.name, previous_mechanic_id=user.id)
        db.session.delete(row)
    db.session.flush()
