"""The public API, version 1: "Authorization: Bearer <API key>". Company-scoped, limited per key
per minute (API_RATE_LIMIT), and every change goes into the activity log. See /api/v1 for the list."""
from functools import wraps

from flask import Blueprint, g, jsonify, request

from app import db
from app.models.company import Company
from app.models.constants import DEFAULT_PRIORITY, PRIORITIES
from app.models.customer import Customer
from app.models.job import Job
from app.models.machine import Machine
from app.models.request import ServiceRequest
from app.models.user import User
from app.services import audit, rate_limit
from app.services.billing import has_feature
from app.services.integrations import SCOPES, emit, job_payload, key_from_header
from app.services.worksheet import record_event
from app.utils.time import utcnow
from app.utils.validation import ValidationError, choice, integer, iso_date, json_body, text
from app.i18n import _

bp = Blueprint("public_api", __name__)
PER_PAGE = 50
MAX_PER_PAGE = 200


def api_key(scope):
    def deco(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            key = key_from_header(request.headers.get("Authorization", ""))
            if not key:
                return jsonify(error=_("A valid API key is needed: Authorization: Bearer <key>.")), 401
            suspended = db.session.get(Company, key.company_id)
            if suspended and suspended.suspended_at:
                return jsonify(error=_("This company's account is suspended. Contact support.")), 403
            if not has_feature(key.company_id, "api"):
                return jsonify(error=_("The API is on the Business plan.")), 403
            if scope not in (key.scopes or []):
                return jsonify(error=_("This key can't do that: it needs the {scope} scope.", scope=scope)), 403
            rate_limit.check(f"api-key:{key.id}", setting="API_RATE_LIMIT")
            rate_limit.record(f"api-key:{key.id}")
            key.last_used_at = utcnow()
            g.api_key = key
            db.session.commit()
            return fn(*args, **kwargs)

        return wrapped

    return deco


def company_id():
    return g.api_key.company_id


def page(query, key, serialize):
    number = integer(request.args, "page", "Page", minimum=1) or 1
    size = integer(request.args, "per_page", "Per page", minimum=1, maximum=MAX_PER_PAGE) or PER_PAGE
    total = query.order_by(None).count()
    rows = query.limit(size).offset((number - 1) * size).all()
    return jsonify(**{key: [serialize(row) for row in rows]}, page=number, per_page=size, total=total)


def iso(value):
    return value.isoformat() if value else None


def job_out(job):
    return job_payload(job) | {"description": job.description, "location": job.location, "created_at": iso(job.created_at)}


def equipment_out(machine):
    return {
        "id": machine.id,
        "name": machine.name,
        "model": machine.model,
        "serial_no": machine.serial_no,
        "status": machine.status,
        "equipment_type": machine.equipment_type,
        "manufacturer": machine.manufacturer,
        "customer_id": machine.customer_id,
        "site_id": machine.site_id,
    }


def customer_out(customer):
    return {"id": customer.id, "name": customer.name, "email": customer.email, "phone": customer.phone}


def request_out(service_request):
    return {
        "id": service_request.id,
        "subject": service_request.subject,
        "description": service_request.description,
        "priority": service_request.priority,
        "status": service_request.status,
        "customer_id": service_request.customer_id,
        "equipment_id": service_request.machine_id,
        "created_at": iso(service_request.created_at),
    }


@bp.get("")
def index():
    """What this version has (no key needed)."""
    return jsonify(
        version="v1",
        authentication="Authorization: Bearer <API key>",
        scopes=list(SCOPES),
        endpoints=[
            "GET /api/v1/jobs (jobs:read) ?status=&page=&per_page=",
            "GET /api/v1/jobs/<id> (jobs:read)",
            "POST /api/v1/jobs (jobs:write)",
            "PATCH /api/v1/jobs/<id> (jobs:write)",
            "GET /api/v1/equipment, /api/v1/equipment/<id> (equipment:read)",
            "GET /api/v1/customers, /api/v1/customers/<id> (customers:read)",
            "GET /api/v1/requests, /api/v1/requests/<id> (requests:read)",
        ],
    )


@bp.get("/jobs")
@api_key("jobs:read")
def jobs():
    query = Job.query.filter_by(company_id=company_id())
    status = request.args.get("status")
    if status:
        query = query.filter_by(status=status)
    return page(query.order_by(Job.id.desc()), "jobs", job_out)


@bp.get("/jobs/<int:jid>")
@api_key("jobs:read")
def job(jid):
    return jsonify(job=job_out(Job.query.filter_by(id=jid, company_id=company_id()).first_or_404()))


def own(model, record_id, label):
    if not record_id:
        return None
    found = model.query.filter_by(id=record_id, company_id=company_id()).first()
    if not found:
        raise ValidationError(_("{label} not found", label=_(label)), 404)
    return found


@bp.post("/jobs")
@api_key("jobs:write")
def create_job():
    data = json_body()
    machine = own(Machine, integer(data, "equipment_id", "Equipment"), "Equipment")
    customer = own(Customer, integer(data, "customer_id", "Customer"), "Customer")
    technician_id = integer(data, "technician_id", "Technician")
    if technician_id and not User.query.filter_by(id=technician_id, company_id=company_id(), role="mechanic", removed_at=None).first():
        raise ValidationError(_("Technician not found"), 404)
    new = Job(
        company_id=company_id(),
        title=text(data, "title", "Title", required=True, max_length=200),
        description=text(data, "description", "Description", required=True),
        priority=choice(data, "priority", PRIORITIES, default=DEFAULT_PRIORITY),
        job_type=text(data, "job_type", "Job type", max_length=80),
        due_date=iso_date(data, "due_date", "Due date"),
        machine_id=machine.id if machine else None,
        customer_id=(machine.customer_id if machine else None) or (customer.id if customer else None),
        mechanic_id=technician_id,
        status="Assigned" if technician_id else "Pending",
    )
    db.session.add(new)
    db.session.flush()
    record_event(new, None, "created", to_status=new.status, note="api")
    if technician_id:
        from app.services.notifications import notify
        from app.services.worksheet import copy_checklist
        from app.i18n import N_

        copy_checklist(new)
        notify(technician_id, N_("New job assigned"), N_("{title} was assigned to you."), "job", title=new.title)
    audit.record("api_job_created", company_id=company_id(), detail=f"{new.title} (key mp_{g.api_key.prefix}_…)")
    emit("job.created", company_id(), job_payload(new))
    db.session.commit()
    return jsonify(job=job_out(new)), 201


@bp.patch("/jobs/<int:jid>")
@api_key("jobs:write")
def update_job(jid):
    """Title, description, priority, job type and due date. Statuses stay with people in the app."""
    found = Job.query.filter_by(id=jid, company_id=company_id()).first_or_404()
    data = json_body()
    if "title" in data:
        found.title = text(data, "title", "Title", required=True, max_length=200)
    if "description" in data:
        found.description = text(data, "description", "Description", required=True)
    if "priority" in data:
        found.priority = choice(data, "priority", PRIORITIES, default=found.priority)
    if "job_type" in data:
        found.job_type = text(data, "job_type", "Job type", max_length=80)
    if "due_date" in data:
        found.due_date = iso_date(data, "due_date", "Due date")
    record_event(found, None, "updated", note="Changed through the API")
    audit.record("api_job_updated", company_id=company_id(), detail=f"{found.title} (key mp_{g.api_key.prefix}_…)")
    db.session.commit()
    return jsonify(job=job_out(found))


@bp.get("/equipment")
@api_key("equipment:read")
def equipment():
    return page(Machine.query.filter_by(company_id=company_id()).order_by(Machine.id), "equipment", equipment_out)


@bp.get("/equipment/<int:mid>")
@api_key("equipment:read")
def one_equipment(mid):
    return jsonify(equipment=equipment_out(Machine.query.filter_by(id=mid, company_id=company_id()).first_or_404()))


@bp.get("/customers")
@api_key("customers:read")
def customers():
    return page(Customer.query.filter_by(company_id=company_id()).order_by(Customer.id), "customers", customer_out)


@bp.get("/customers/<int:cid>")
@api_key("customers:read")
def customer(cid):
    return jsonify(customer=customer_out(Customer.query.filter_by(id=cid, company_id=company_id()).first_or_404()))


@bp.get("/requests")
@api_key("requests:read")
def requests():
    return page(ServiceRequest.query.filter_by(company_id=company_id()).order_by(ServiceRequest.id.desc()), "requests", request_out)


@bp.get("/requests/<int:rid>")
@api_key("requests:read")
def one_request(rid):
    return jsonify(request=request_out(ServiceRequest.query.filter_by(id=rid, company_id=company_id()).first_or_404()))
