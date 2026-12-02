"""Multiple branches (Business plan).

A company can have branches. Technicians, customers, equipment and jobs belong to one; a record
with no branch counts as the default branch's (the migration and the first branch made put
existing records into the default one, and new records get one when they're saved).

A manager with a branch_id is that branch's manager: every query a request makes is narrowed to
their branch, centrally (a loader criteria on each scoped model, installed with install()), so no
route can return or change another branch's records. Company-wide settings (billing, plans,
checklists, forms, services, automations, custom fields, failure codes, company settings, export
and deletion) are for owners: managers without a branch, who see every branch, or one at a time
with the X-Branch-Id header (the app's branch switcher).
"""
from flask import g, has_request_context, request
from sqlalchemy import and_, event, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, with_loader_criteria

from app import db
from app.models.branch import Branch
from app.models.customer import Customer
from app.models.job import Job
from app.models.machine import Machine
from app.models.user import User
from app.utils.validation import ValidationError
from app.i18n import N_, _

DEFAULT_NAME = N_("Main branch")
# Changing these is for owners: they're shared by every branch.
OWNER_ONLY_PREFIXES = (
    "/api/billing",
    "/api/checklists",
    "/api/catalog",
    "/api/forms",
    "/api/failure-codes",
    "/api/automations",
    "/api/custom/",
    "/api/company",
    "/api/branches",
    "/api/sms",
    "/api/integrations",
)


# Even reading these is for owners: payments and the activity log are the whole company's.
OWNER_ONLY_READS = ("/api/billing/payments", "/api/billing/test", "/api/company/activity")


class Scope:
    def __init__(self, branch_id, is_default):
        self.branch_id = branch_id
        self.is_default = is_default


def default_branch(company_id):
    return Branch.query.filter_by(company_id=company_id, is_default=True).execution_options(skip_branch_scope=True).first()


def ensure_default_branch(company_id):
    """The company's default branch, made (with every record put into it) the first time."""
    from app.models.company import Company
    from app.i18n import speaking

    branch = default_branch(company_id)
    if branch:
        return branch
    company = db.session.get(Company, company_id)
    with speaking(company.language if company else None):
        name = _(DEFAULT_NAME)
    # Two requests at the same moment can both get here (the first page after buying the plan asks
    # twice): the unique (company, name) keeps one branch, and the other request uses it.
    try:
        with db.session.begin_nested():
            branch = Branch(company_id=company_id, name=name, is_default=True)
            db.session.add(branch)
            db.session.flush()
    except IntegrityError:
        branch = default_branch(company_id)
        if branch is None:
            raise
        return branch
    for model in (Job, Machine, Customer):
        db.session.execute(
            db.update(model).where(model.company_id == company_id, model.branch_id.is_(None)).values(branch_id=branch.id).execution_options(skip_branch_scope=True)
        )
    db.session.execute(
        db.update(User)
        .where(User.company_id == company_id, User.role == "mechanic", User.branch_id.is_(None))
        .values(branch_id=branch.id)
        .execution_options(skip_branch_scope=True)
    )
    return branch


def is_owner(user):
    return user.role == "boss" and not user.branch_id


def scope_for(user):
    """The branch this request sees: a branch manager's own, or the one an owner picked; None
    for everything."""
    from app.services.billing import has_feature

    if user.role != "boss" or not has_feature(user.company_id, "branches"):
        return None
    branch_id = user.branch_id
    if not branch_id:
        asked = request.headers.get("X-Branch-Id", "") if has_request_context() else ""
        if not asked.isdigit():
            return None
        branch_id = int(asked)
    branch = Branch.query.filter_by(id=branch_id, company_id=user.company_id).first()
    if not branch:
        if user.branch_id:
            raise ValidationError(_("Your branch no longer exists. Ask an owner."), 403)
        return None
    return Scope(branch.id, branch.is_default)


def check_request(user):
    """Called once the user is known: sets the request's branch scope, and keeps branch managers
    out of company-wide settings."""
    g.branch_scope = scope_for(user)
    owner_only = request.path.startswith(OWNER_ONLY_PREFIXES) and (request.method != "GET" or request.path.startswith(OWNER_ONLY_READS))
    if user.role == "boss" and user.branch_id and owner_only:
        from app.services.billing import has_feature

        if has_feature(user.company_id, "branches"):
            raise ValidationError(_("Only an owner can change this: it applies to every branch."), 403)


def in_branch(column, scope):
    if scope.is_default:
        return or_(column == scope.branch_id, column.is_(None))
    return column == scope.branch_id


_installed = False
_listeners = ()


def install():
    """Narrow every ORM query in a branch-scoped request to the branch. The listeners belong to
    the Session class, so they're added once however many apps are made (the tests make many)."""
    global _installed
    if _installed:
        return
    _installed = True

    @event.listens_for(Session, "do_orm_execute")
    def narrow(state):
        if not has_request_context() or state.execution_options.get("skip_branch_scope"):
            return
        scope = g.get("branch_scope")
        if not scope or not (state.is_select or state.is_update or state.is_delete):
            return
        from app.models.equipment import MaintenancePlan, Meter, Site
        from app.models.invoicing import Invoice, InvoicePayment, Quote
        from app.models.mpesa import MpesaRequest
        from app.models.timeoff import TimeOff
        from app.models.location import LocationPoint, Shift
        from app.models.reliability import Downtime
        from app.models.request import CustomerMessage, ServiceRequest
        from app.models.review import Review
        from app.models.service_record import ServiceRecord

        machines = select(Machine.id).where(in_branch(Machine.branch_id, scope))
        customers = select(Customer.id).where(in_branch(Customer.branch_id, scope))
        mechanics = select(User.id).where(User.role == "mechanic", in_branch(User.branch_id, scope))
        options = [
            with_loader_criteria(Job, in_branch(Job.branch_id, scope), include_aliases=True),
            with_loader_criteria(Machine, in_branch(Machine.branch_id, scope), include_aliases=True),
            with_loader_criteria(Customer, in_branch(Customer.branch_id, scope), include_aliases=True),
            # Managers aren't branch records; technicians are, and customers' accounts go with their customer.
            with_loader_criteria(
                User,
                or_(
                    User.role == "boss",
                    and_(User.role == "mechanic", in_branch(User.branch_id, scope)),
                    and_(User.role == "customer", User.customer_id.in_(customers)),
                ),
                include_aliases=True,
            ),
            with_loader_criteria(Branch, Branch.id == scope.branch_id, include_aliases=True),
            with_loader_criteria(ServiceRecord, ServiceRecord.machine_id.in_(machines), include_aliases=True),
            with_loader_criteria(Review, Review.machine_id.in_(machines), include_aliases=True),
            with_loader_criteria(MaintenancePlan, MaintenancePlan.machine_id.in_(machines), include_aliases=True),
            with_loader_criteria(Meter, Meter.machine_id.in_(machines), include_aliases=True),
            with_loader_criteria(Downtime, Downtime.machine_id.in_(machines), include_aliases=True),
            with_loader_criteria(Site, Site.customer_id.in_(customers), include_aliases=True),
            # Quotes and invoices belong to a customer, so they follow the customer's branch.
            with_loader_criteria(Quote, Quote.customer_id.in_(customers), include_aliases=True),
            with_loader_criteria(Invoice, Invoice.customer_id.in_(customers), include_aliases=True),
            with_loader_criteria(MpesaRequest, MpesaRequest.invoice_id.in_(select(Invoice.id).where(Invoice.customer_id.in_(customers))), include_aliases=True),
            with_loader_criteria(InvoicePayment, InvoicePayment.invoice_id.in_(select(Invoice.id).where(Invoice.customer_id.in_(customers))), include_aliases=True),
            with_loader_criteria(ServiceRequest, ServiceRequest.customer_id.in_(customers), include_aliases=True),
            with_loader_criteria(CustomerMessage, CustomerMessage.customer_id.in_(customers), include_aliases=True),
            with_loader_criteria(Shift, Shift.user_id.in_(mechanics), include_aliases=True),
            with_loader_criteria(TimeOff, TimeOff.user_id.in_(mechanics), include_aliases=True),
            with_loader_criteria(LocationPoint, LocationPoint.user_id.in_(mechanics), include_aliases=True),
        ]
        state.statement = state.statement.options(*options)

    @event.listens_for(Session, "before_flush")
    def fill_branch(session, _context, _instances):
        """New records take a branch: a job its equipment's or customer's (else the manager's
        scope), equipment its customer's, a customer the manager's."""
        scope = g.get("branch_scope") if has_request_context() else None
        for item in session.new:
            if not hasattr(item, "branch_id") or item.branch_id or isinstance(item, (Branch,)):
                continue
            if isinstance(item, Job):
                machine = session.get(Machine, item.machine_id) if item.machine_id else None
                customer = session.get(Customer, item.customer_id) if item.customer_id else None
                item.branch_id = (machine.branch_id if machine else None) or (customer.branch_id if customer else None) or (scope.branch_id if scope else None)
            elif isinstance(item, Machine):
                customer = session.get(Customer, item.customer_id) if item.customer_id else None
                item.branch_id = (customer.branch_id if customer else None) or (scope.branch_id if scope else None)
            elif isinstance(item, Customer) and scope:
                item.branch_id = scope.branch_id

    global _listeners
    _listeners = (narrow, fill_branch)

