import base64
import binascii
import io
import re
import uuid
from zoneinfo import available_timezones

from flask import Blueprint, jsonify, request, send_file
from PIL import Image
from sqlalchemy import or_

from app import db
from app.services.feedback import MAX_DELAY_DAYS
from app.models.company import Company
from app.models.customer import Customer
from app.models.invitation import Invitation
from app.models.job import Job
from app.models.machine import Machine
from app.models.security import AuditEvent
from app.models.user import User
from app.services import audit, rate_limit
from app.services.company_data import cancel_deletion, request_deletion
from app.services.booking import minutes_of
from app.services.data_export import build_export
from app.services.storage import storage
from app.i18n import LANGUAGES, N_, _
from app.utils.auth import current_user, limited, roles
from app.utils.time import utcnow
from app.utils.validation import ValidationError, choice, coordinates, integer, json_body, text

# The currencies a company can show money in (more can be added; amounts are stored in cents).
CURRENCIES = ("KES", "TZS", "UGX", "RWF", "ETB", "NGN", "GHS", "ZAR", "USD", "EUR", "GBP")
UNITS = ("metric", "imperial")

bp = Blueprint("company", __name__)


@bp.get("")
@roles("boss", "mechanic", "customer")
def company():
    user = current_user()
    record = db.get_or_404(Company, user.company_id)
    bosses = User.query.filter_by(company_id=user.company_id, role="boss", removed_at=None).order_by(User.name).all()
    return jsonify(
        company={
            "id": record.id,
            "name": record.name,
            "location": record.location,
            "contacts": [{"name": boss.name, "email": boss.email} for boss in bosses],
        }
    )


def invited(company_id, role):
    """An invitation that was accepted or can still be."""
    return (
        Invitation.query.filter(
            Invitation.company_id == company_id,
            Invitation.role == role,
            or_(Invitation.used.is_(True), Invitation.expires_at > utcnow()),
        ).first()
        is not None
    )


@bp.get("/setup")
@roles("boss")
def setup():
    """The "Get set up" guide on a new company's dashboard. Each step is worked out from real data."""
    user = current_user()
    company = db.get_or_404(Company, user.company_id)
    has_customer = Customer.query.filter_by(company_id=company.id).first() is not None
    steps = [
        {"key": "verify", "done": user.email_verified_at is not None},
        {"key": "customer", "done": has_customer or invited(company.id, "customer")},
        # Machines belong to a customer, so this waits until one has joined.
        {"key": "machine", "done": Machine.query.filter_by(company_id=company.id).first() is not None, "waiting": not has_customer},
        {"key": "mechanic", "done": User.query.filter_by(company_id=company.id, role="mechanic", removed_at=None).first() is not None or invited(company.id, "mechanic")},
        {"key": "job", "done": Job.query.filter_by(company_id=company.id).first() is not None},
    ]
    return jsonify(dismissed=company.setup_dismissed_at is not None, steps=steps)


@bp.post("/setup/dismiss")
@roles("boss")
def dismiss_setup():
    company = db.get_or_404(Company, current_user().company_id)
    company.setup_dismissed_at = company.setup_dismissed_at or utcnow()
    db.session.commit()
    return jsonify(ok=True)


def settings_out(company):
    return {
        "timezone": company.timezone,
        "currency": company.currency,
        "units": company.units,
        "language": company.language,
        "booking": booking_out(company),
        # Where technicians start the day: the first point of a planned route.
        "base": {"latitude": company.base_latitude, "longitude": company.base_longitude} if company.base_latitude is not None else None,
        # On certificates and service reports. The address changes with each new logo.
        "logo_url": logo_url(company),
        # "How did we do?" emails after completed jobs.
        "feedback": {"enabled": company.feedback_enabled, "delay_days": company.feedback_delay_days, "review_link": company.review_link},
    }


def logo_url(company):
    return f"/api/company/logo?v={company.logo_key.rsplit('-', 1)[-1].split('.')[0][:12]}" if company.logo_key else None


def booking_out(company):
    return {
        "days": [int(day) for day in company.booking_days.split(",") if day],
        "start": company.booking_start,
        "end": company.booking_end,
        "inspection_minutes": company.inspection_minutes,
        "repair_minutes": company.repair_minutes,
        "travel_minutes": company.travel_minutes,
        "notice_hours": company.booking_notice_hours,
        "window_days": company.booking_window_days,
    }


CLOCK = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def clock_time(data, field, label):
    value = text(data, field, label, required=True, max_length=5)
    if not CLOCK.match(value):
        raise ValidationError(_("{label} must be a time like 08:00", label=_(label)))
    return value


def update_booking(company, data):
    """When customers can book visits, and how long visits take (app/services/booking.py)."""
    if "days" in data:
        days = data["days"]
        if not isinstance(days, list) or not days or any(not isinstance(day, int) or isinstance(day, bool) or not 1 <= day <= 7 for day in days):
            raise ValidationError(_("Choose at least one day for bookings"))
        company.booking_days = ",".join(str(day) for day in sorted(set(days)))
    if "start" in data:
        company.booking_start = clock_time(data, "start", N_("Bookings start"))
    if "end" in data:
        company.booking_end = clock_time(data, "end", N_("Bookings end"))
    if company.booking_end <= company.booking_start:
        raise ValidationError(_("Bookings must end after they start"))
    limits = {
        "inspection_minutes": (N_("Inspection length (minutes)"), 15, 24 * 60),
        "repair_minutes": (N_("Repair length (minutes)"), 15, 24 * 60),
        "travel_minutes": (N_("Travel time between visits (minutes)"), 0, 240),
        "notice_hours": (N_("Notice needed (hours)"), 0, 24 * 14),
        "window_days": (N_("How far ahead customers can book (days)"), 1, 90),
    }
    columns = {"notice_hours": "booking_notice_hours", "window_days": "booking_window_days"}
    for field, (label, minimum, maximum) in limits.items():
        if field in data:
            setattr(company, columns.get(field, field), integer(data, field, label, required=True, minimum=minimum, maximum=maximum))
    day = minutes_of(company.booking_end) - minutes_of(company.booking_start)
    if max(company.inspection_minutes, company.repair_minutes) > day:
        raise ValidationError(_("A visit has to fit in one working day ({count} minutes).", count=day))


def update_feedback(company, data):
    """Customer feedback emails: on or off, the days after completion, and the public review page."""
    if "enabled" in data:
        if not isinstance(data["enabled"], bool):
            raise ValidationError(_("{label} must be true or false", label=_("Feedback emails")))
        company.feedback_enabled = data["enabled"]
    if "delay_days" in data:
        company.feedback_delay_days = integer(data, "delay_days", N_("Days after completion"), required=True, minimum=0, maximum=MAX_DELAY_DAYS)
    if "review_link" in data:
        link = text(data, "review_link", N_("Public review page"), max_length=500)
        if link and not re.match(r"^https://[^\s/$.?#][^\s]*$", link):
            raise ValidationError(_("The review page must be a full https:// address"))
        company.review_link = link


@bp.get("/settings")
@roles("boss")
def settings():
    company = db.get_or_404(Company, current_user().company_id)
    return jsonify(
        settings=settings_out(company),
        currencies=CURRENCIES,
        units=UNITS,
        timezones=sorted(available_timezones()),
        languages=[{"code": code, "name": name} for code, (name, _rtl) in LANGUAGES.items()],
    )


@bp.patch("/settings")
@roles("boss")
def update_settings():
    """Company-wide settings: the time zone everyone's times are shown in, the currency and units
    for money and distances, and the language new members start in."""
    company = db.get_or_404(Company, current_user().company_id)
    data = json_body()
    if "timezone" in data:
        zone = text(data, "timezone", "Time zone", required=True, max_length=64)
        if zone not in available_timezones():
            raise ValidationError(_("Choose a time zone from the list"))
        company.timezone = zone
    company.currency = choice(data, "currency", CURRENCIES, "Currency", default=company.currency)
    company.units = choice(data, "units", UNITS, "Units", default=company.units)
    company.language = choice(data, "language", tuple(LANGUAGES), "Language", default=company.language)
    if "booking" in data:
        if not isinstance(data["booking"], dict):
            raise ValidationError(_("Send the request as JSON."))
        update_booking(company, data["booking"])
    if "base" in data:
        company.base_latitude, company.base_longitude = coordinates(data, "base", N_("Where technicians start"))
    if "feedback" in data:
        if not isinstance(data["feedback"], dict):
            raise ValidationError(_("Send the request as JSON."))
        update_feedback(company, data["feedback"])
    db.session.commit()
    return jsonify(settings=settings_out(company))


def confirm_password(user, data):
    password = data.get("password")
    if not isinstance(password, str) or not user.check_password(password):
        raise ValidationError(_("Your current password is incorrect"))


@bp.get("/activity")
@roles("boss")
def activity():
    """The activity log, newest first, 50 at a time (?before=<id> for the next page)."""
    user = current_user()
    query = AuditEvent.query.filter_by(company_id=user.company_id)
    before = request.args.get("before", type=int)
    if before:
        query = query.filter(AuditEvent.id < before)
    events = query.order_by(AuditEvent.id.desc()).limit(51).all()
    return jsonify(events=[audit.event_out(event) for event in events[:50]], more=len(events) > 50)


@bp.post("/export")
@roles("boss")
def export():
    """Download everything as a ZIP. Asks for the password again: it's the whole company's data."""
    user = current_user()
    key = f"export:{user.company_id}"
    rate_limit.check(key, setting="EXPORT_RATE_LIMIT")
    confirm_password(user, json_body())
    rate_limit.record(key)
    audit.record("data_exported", user=user)
    db.session.commit()
    data, filename = build_export(user.company_id)
    return send_file(io.BytesIO(data), mimetype="application/zip", as_attachment=True, download_name=filename)


@bp.post("/delete")
@roles("boss")
def delete_company_request():
    """'Delete my company': type the company's name and your password. Everyone is signed out,
    and everything is deleted in 30 days unless a manager cancels."""
    user = current_user()
    company = db.get_or_404(Company, user.company_id)
    if company.is_demo:
        raise ValidationError(_("Demo companies delete themselves after 24 hours."))
    data = json_body()
    confirm_password(user, data)
    if str(data.get("company_name") or "").strip().casefold() != company.name.strip().casefold():
        raise ValidationError(_("Type the company's name exactly as it is shown."))
    if company.deletion_due_at:
        raise ValidationError(_("This company is already waiting to be deleted."), 409)
    request_deletion(company, user)
    audit.record("deletion_requested", user=user)
    # Sign everyone out, the manager included: the next sign-in shows the deletion date.
    for member in User.query.filter_by(company_id=company.id):
        member.token_version = (member.token_version or 0) + 1
    db.session.commit()
    return jsonify(deletion_due=company.deletion_due_at.isoformat())


@bp.post("/delete/cancel")
@roles("boss")
def cancel_company_deletion():
    user = current_user()
    company = db.get_or_404(Company, user.company_id)
    if not company.deletion_due_at:
        raise ValidationError(_("This company isn't waiting to be deleted."), 409)
    cancel_deletion(company)
    audit.record("deletion_cancelled", user=user)
    db.session.commit()
    return jsonify(ok=True)


LOGO_TYPES = {"image/png": (".png", b"\x89PNG\r\n\x1a\n"), "image/jpeg": (".jpg", b"\xff\xd8\xff")}
MAX_LOGO_BYTES = 1024 * 1024
MAX_LOGO_PIXELS = 4000 * 4000


@bp.put("/logo")
@roles("boss")
@limited("upload", "UPLOAD_RATE_LIMIT")
def upload_logo():
    """The company's logo, as a PNG or JPEG data URL of up to 1 MB."""
    company = db.get_or_404(Company, current_user().company_id)
    image = json_body().get("image")
    match = re.match(r"^data:(image/(?:png|jpeg));base64,(.+)$", image, re.S) if isinstance(image, str) else None
    if not match:
        raise ValidationError(_("The logo must be a PNG or JPEG image"))
    content_type = match.group(1)
    try:
        data = base64.b64decode(match.group(2), validate=True)
    except (binascii.Error, ValueError):
        raise ValidationError(_("The logo must be a PNG or JPEG image")) from None
    extension, magic = LOGO_TYPES[content_type]
    if len(data) > MAX_LOGO_BYTES:
        raise ValidationError(_("The logo is too large; the limit is {size} MB.", size=1), 413)
    try:
        picture = Image.open(io.BytesIO(data))
        valid = data.startswith(magic) and picture.width * picture.height <= MAX_LOGO_PIXELS
        picture.verify()
    except Exception:  # noqa: BLE001 - anything Pillow can't read isn't a logo
        valid = False
    if not valid:
        raise ValidationError(_("The logo must be a PNG or JPEG image"))
    old = company.logo_key
    company.logo_key = f"{company.id}/logo-{uuid.uuid4().hex}{extension}"
    company.logo_content_type = content_type
    storage().put(company.logo_key, data, content_type)
    db.session.commit()
    if old:
        storage().delete(old)
    return jsonify(settings=settings_out(company))


@bp.delete("/logo")
@roles("boss")
def delete_logo():
    company = db.get_or_404(Company, current_user().company_id)
    if company.logo_key:
        old = company.logo_key
        company.logo_key = company.logo_content_type = None
        db.session.commit()
        storage().delete(old)
    return jsonify(settings=settings_out(company))


@bp.get("/logo")
@roles("boss", "mechanic", "customer")
def logo():
    company = db.get_or_404(Company, current_user().company_id)
    if not company.logo_key:
        return jsonify(error=_("No logo")), 404
    return send_file(io.BytesIO(storage().read(company.logo_key)), mimetype=company.logo_content_type, max_age=3600)
