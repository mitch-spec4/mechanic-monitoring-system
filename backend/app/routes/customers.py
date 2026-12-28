import secrets
from datetime import timedelta

from flask import Blueprint, g, jsonify

from app import db
from app.services.custom_fields import read_custom, values_out
from app.models.customer import Customer
from app.models.equipment import Site
from app.models.invitation import Invitation
from app.models.invoicing import Invoice, Quote
from app.models.job import Job
from app.models.machine import Machine
from app.models.request import CustomerMessage, ServiceRequest
from app.models.review import Review
from app.models.service_record import ServiceRecord
from app.models.sms import SmsMessage
from app.models.user import User
from app.routes.machines import out as machine_out
from app.routes.services import out as record_out
from app.services.accounts import forget_sign_in, send_invitation
from app.services.billing import check_mechanic_limit, require_active
from app.services.machine_work import with_work
from app.utils.auth import CUSTOMER_PERMISSIONS, current_user, limited, roles
from app.utils.time import utcnow
from app.utils.validation import ValidationError, integer, json_body, text
from app.utils.validation import email as read_email
from app.i18n import _
from app.services import audit
from app.models.security import AuditEvent

bp = Blueprint("customers", __name__)
INVITATION_DAYS = 7


def customer_out(customer, logins=None):
    """`logins` ({customer id: their first sign-in}) saves a query per customer in a list."""
    if logins is None:
        login_user = User.query.filter_by(customer_id=customer.id, role="customer", removed_at=None).order_by(User.id).first()
    else:
        login_user = logins.get(customer.id)
    return {
        "id": customer.id,
        "name": customer.name,
        "email": customer.email,
        "phone": customer.phone,
        "user_id": login_user.id if login_user else None,
        "two_factor_enabled": bool(login_user and login_user.totp_enabled_at),
        "branch_id": customer.branch_id,
        "sms_opt_out": customer.sms_opt_out,
    }


def machines_for(company_id, customer_ids):
    """Machines (with their needs-work reasons) grouped by customer."""
    machines = Machine.query.filter(Machine.company_id == company_id, Machine.customer_id.in_(customer_ids)).order_by(Machine.name).all()
    rows = with_work([machine_out(machine) for machine in machines], company_id)
    grouped = {customer_id: [] for customer_id in customer_ids}
    for row in rows:
        grouped[row["customer_id"]].append(row)
    return grouped


@bp.get("")
@roles("boss")
def customers():
    company_id = current_user().company_id
    rows = Customer.query.filter_by(company_id=company_id).order_by(Customer.name).all()
    machines = machines_for(company_id, [customer.id for customer in rows])
    logins = {}
    for person in User.query.filter(User.company_id == company_id, User.role == "customer", User.removed_at.is_(None)).order_by(User.id.desc()):
        logins[person.customer_id] = person  # the lowest id wins, as in customer_out
    result = []
    for customer in rows:
        data = customer_out(customer, logins)
        data["machine_count"] = len(machines[customer.id])
        data["needs_work_count"] = sum(1 for machine in machines[customer.id] if machine["needs_work"])
        result.append(data)
    return jsonify(customers=result)


@bp.get("/<int:cid>")
@roles("boss")
def customer_detail(cid):
    """A customer with every machine (those needing work first) and their recent service history."""
    company_id = current_user().company_id
    customer = Customer.query.filter_by(id=cid, company_id=company_id).first_or_404()
    machines = machines_for(company_id, [customer.id])[customer.id]
    machines.sort(key=lambda machine: (not machine["needs_work"], machine["status"] == "Retired", machine["name"].lower()))
    jobs = Job.query.filter_by(company_id=company_id, customer_id=customer.id)
    records = (
        ServiceRecord.query.filter_by(company_id=company_id, customer_id=customer.id)
        .order_by(ServiceRecord.service_date.desc(), ServiceRecord.id.desc())
        .limit(10)
        .all()
    )
    sites = Site.query.filter_by(customer_id=customer.id).order_by(Site.name).all()
    data = customer_out(customer)
    data.update(
        sites=[
            {"id": site.id, "name": site.name, "address": site.address, "notes": site.notes, "machine_count": sum(1 for m in machines if m["site_id"] == site.id)}
            for site in sites
        ],
        machines=machines,
        needs_work_count=sum(1 for machine in machines if machine["needs_work"]),
        job_count=jobs.count(),
        completed_job_count=jobs.filter_by(status="Completed").count(),
        records=[record_out(record) for record in records],
        custom_fields=values_out(customer, "customer", current_user()),
    )
    return jsonify(customer=data)


@bp.get("/me")
@roles("customer")
def me():
    user = current_user()
    customer = Customer.query.filter_by(id=user.customer_id, company_id=user.company_id).first_or_404()
    return jsonify(customer=customer_out(customer))


def contact_out(person):
    allowed = person.customer_permissions or {}
    return {"id": person.id, "name": person.name, "email": person.email, "permissions": {key: bool(allowed.get(key, True)) for key in CUSTOMER_PERMISSIONS}}


@bp.get("/<int:cid>/contacts")
@roles("boss")
def contacts(cid):
    """The people who can sign in for this customer, and what each may do."""
    user = current_user()
    customer = Customer.query.filter_by(id=cid, company_id=user.company_id).first_or_404()
    people = User.query.filter_by(customer_id=customer.id, role="customer", removed_at=None).order_by(User.id).all()
    return jsonify(contacts=[contact_out(person) for person in people])


@bp.put("/contacts/<int:uid>/permissions")
@roles("boss")
def set_permissions(uid):
    """Switch a contact's abilities on or off: billing (see and pay quotes and invoices), approve (answer quotes), request (ask for service)."""
    user = current_user()
    person = User.query.filter_by(id=uid, company_id=user.company_id, role="customer", removed_at=None).first_or_404()
    data = json_body()
    allowed = dict(person.customer_permissions or {})
    for key in CUSTOMER_PERMISSIONS:
        if key in data:
            if not isinstance(data[key], bool):
                raise ValidationError(_("{label} must be true or false", label=key))
            allowed[key] = data[key]
    person.customer_permissions = allowed
    audit.record("permissions_changed", user=user, detail=person.email)
    db.session.commit()
    return jsonify(contact=contact_out(person))


@bp.post("/invite")
@roles("boss")
@limited("invite", "INVITE_RATE_LIMIT")
def invite():
    user = current_user()
    data = json_body()
    name = text(data, "name", "Name", required=True, max_length=150)
    email = read_email(data)
    role = data.get("role") or "customer"
    if role not in {"customer", "mechanic"}:
        raise ValidationError(_("Only customers and technicians can be invited"))
    if User.query.filter_by(email=email).first():
        raise ValidationError(_("This email address already has an account"), 409)
    if not user.email_verified_at:
        # Invitations are emailed, so an unconfirmed account can't make the app email strangers.
        raise ValidationError(
            _(
                "Confirm your email address first: open the link we sent to {email}. You can send a new link from the banner at the top of the page.",
                email=user.email,
            ),
            403,
        )
    require_active(user.company_id, _("invite people"))
    if role == "mechanic":
        check_mechanic_limit(user.company_id)

    existing = None
    if data.get("customer_id"):
        # Another contact for a customer the company already has (a customer's own people, not a new customer).
        if role != "customer":
            raise ValidationError(_("Only a customer can have another contact"))
        existing = Customer.query.filter_by(id=integer(data, "customer_id", "Customer"), company_id=user.company_id).first()
        if not existing:
            raise ValidationError(_("Customer not found"), 404)
    code = "DK-" + secrets.token_hex(5).upper()
    invitation = Invitation(
        customer_id=existing.id if existing else None,
        code=code,
        company_id=user.company_id,
        customer_name=name,
        email=email,
        role=role,
        expires_at=utcnow() + timedelta(days=INVITATION_DAYS),
        # A branch manager's (or an owner looking at one branch) invitations join that branch.
        branch_id=branch_scope.branch_id if (branch_scope := g.get("branch_scope")) else None,
    )
    db.session.add(invitation)
    audit.record("invitation_sent", user=user, detail=email)
    db.session.commit()
    emailed = send_invitation(invitation, user)
    return jsonify(code=code, expires_at=invitation.expires_at.isoformat(), emailed=emailed), 201


@bp.patch("/<int:cid>")
@roles("boss")
def update_customer(cid):
    customer = Customer.query.filter_by(id=cid, company_id=current_user().company_id).first_or_404()
    data = json_body()
    if "name" in data:
        customer.name = text(data, "name", "Name", required=True, max_length=150)
    if "phone" in data:
        customer.phone = text(data, "phone", "Phone", max_length=50)
    if "email" in data:
        # The contact email; a customer's sign-in email is managed on their user account.
        customer.email = read_email(data)
    if "custom" in data:
        customer.custom = read_custom(data, customer.company_id, "customer", customer.custom)
    if "sms_opt_out" in data:
        if not isinstance(data["sms_opt_out"], bool):
            raise ValidationError(_("{label} must be one of: {options}", label=_("No text messages"), options="true, false"))
        customer.sms_opt_out = data["sms_opt_out"]
    db.session.commit()
    return jsonify(ok=True, customer=customer_out(customer))


@bp.delete("/<int:cid>")
@roles("boss")
def delete_customer(cid):
    customer = Customer.query.filter_by(id=cid, company_id=current_user().company_id).first_or_404()
    has_history = any(
        model.query.filter_by(customer_id=customer.id).first()
        for model in (Machine, Job, ServiceRecord, ServiceRequest, Review, Quote, Invoice)
    )
    if has_history:
        return jsonify(error=_("This customer has equipment, service history, quotations or invoices and cannot be deleted.")), 409

    # Their chat with the company, texts, invitations and sites go with them.
    for model in (CustomerMessage, SmsMessage, Invitation, Site):
        model.query.filter_by(customer_id=customer.id).delete()
    for customer_user in User.query.filter_by(customer_id=customer.id).all():
        forget_sign_in(customer_user)
        AuditEvent.query.filter_by(user_id=customer_user.id).update({"user_id": None})
        db.session.delete(customer_user)
    db.session.flush()
    audit.record("customer_deleted", user=current_user(), detail=customer.name)
    db.session.delete(customer)
    db.session.commit()
    return jsonify(ok=True)
