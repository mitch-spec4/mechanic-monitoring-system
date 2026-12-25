"""Quotations, invoices and the payments recorded against them.

Managers write, send, issue and record. Customers see what was sent to them, approve or reject
quotes, and download invoices and receipts. Nothing here moves money: a payment is a record that
someone at the company made after receiving it (live payment providers come later, switched off)."""
from decimal import Decimal, InvalidOperation

from flask import Blueprint, jsonify, make_response

from app import db
from app.i18n import N_, _
from app.models.company import Company
from app.models.constants import PAYMENT_METHODS
from app.models.customer import Customer
from app.models.invoicing import Invoice, InvoicePayment, Quote
from app.models.job import Job
from app.models.user import User
from app.services import audit, invoicing, mpesa
from app.services.equipment import company_today
from app.services.notifications import notify, notify_bosses
from app.utils.auth import current_user, limited, require_permission, roles
from app.utils.pages import listing, only
from app.utils.time import utcnow
from app.utils.validation import ValidationError, choice, integer, iso_date, json_body, money, text
bp = Blueprint("invoicing", __name__)


def today(company_id):
    """Today where the company is (a payment at 1 a.m. in Nairobi belongs to that day, not UTC's)."""
    return company_today(db.session.get(Company, company_id))


def not_found():
    raise ValidationError(_("Not found"), 404)


# ---------- Settings ----------


def settings_out(company):
    return {
        "tax_percent": float(company.tax_percent or 0),
        "tax_label": company.tax_label,
        "terms": company.invoice_terms,
        "payment_instructions": company.payment_instructions,
        "currency": company.currency,
    }


@bp.get("/settings")
@roles("boss")
def get_settings():
    return jsonify(settings=settings_out(db.get_or_404(Company, current_user().company_id)))


@bp.patch("/settings")
@roles("boss")
def update_settings():
    company = db.get_or_404(Company, current_user().company_id)
    data = json_body()
    if "tax_percent" in data:
        try:
            rate = Decimal(str(data["tax_percent"] or 0).strip())
        except InvalidOperation:
            raise ValidationError(_("{label} must be a number", label=_("Tax rate"))) from None
        if not rate.is_finite() or rate < 0 or rate > 100 or rate != rate.quantize(Decimal("0.01")):
            raise ValidationError(_("The tax rate must be between 0 and 100, with at most two decimals"))
        company.tax_percent = rate
    if "tax_label" in data:
        company.tax_label = text(data, "tax_label", N_("Tax name"), required=True, max_length=20)
    if "terms" in data:
        company.invoice_terms = text(data, "terms", N_("Terms"), max_length=2000)
    if "payment_instructions" in data:
        company.payment_instructions = text(data, "payment_instructions", N_("How to pay"), max_length=1000)
    db.session.commit()
    return jsonify(settings=settings_out(company))


# ---------- Shared ----------


def customer_users(customer_id):
    return User.query.filter_by(customer_id=customer_id, role="customer", removed_at=None).all()


def read_common(data, document, company):
    """Lines, discount and terms from a request body, onto a quote or invoice that isn't final."""
    if "lines" in data:
        document.lines = invoicing.read_lines(data)
    if "discount" in data:
        document.discount_cents = money(data, "discount", "Discount") or 0
    if "terms" in data:
        document.terms = text(data, "terms", N_("Terms"), max_length=2000)
    invoicing.check_amounts(document)


def check_job_and_customer(data, company_id):
    customer = Customer.query.filter_by(id=integer(data, "customer_id", "Customer", required=True), company_id=company_id).first()
    if not customer:
        raise ValidationError(_("Customer not found"), 404)
    job_id = integer(data, "job_id", "Job")
    if job_id:
        job = Job.query.filter_by(id=job_id, company_id=company_id).first()
        if not job or job.customer_id != customer.id:
            raise ValidationError(_("That job isn't this customer's"), 404)
    return customer, job_id


def load(model, doc_id, user, *, customer_sees=()):
    """A document of the user's company; a customer only gets their own, in the states they may see."""
    require_permission(user, "billing")
    document = model.query.filter_by(id=doc_id, company_id=user.company_id).first()
    if not document:
        not_found()
    if user.role == "customer" and (document.customer_id != user.customer_id or document.status not in customer_sees):
        not_found()
    return document


def pdf_response(data, name):
    response = make_response(data)
    response.headers["Content-Type"] = "application/pdf"
    response.headers["Content-Disposition"] = f'inline; filename="{name}.pdf"'
    return response


# ---------- Quotes ----------

QUOTE_VISIBLE = ("Sent", "Approved", "Rejected")


def quote_out(quote, company=None):
    company = company or db.session.get(Company, quote.company_id)
    return {
        "id": quote.id,
        "number": quote.number,
        "status": quote.status,
        "display_status": invoicing.quote_display_status(quote, today(quote.company_id)),
        "customer_id": quote.customer_id,
        "customer_name": invoicing.customer_name(quote.customer_id),
        "job_id": quote.job_id,
        "lines": invoicing.lines_out(quote),
        **invoicing.totals(quote),
        "tax_percent": float(quote.tax_percent or 0),
        "tax_label": quote.tax_label,
        "currency": company.currency,
        "valid_until": quote.valid_until.isoformat() if quote.valid_until else None,
        "terms": quote.terms,
        "created_at": quote.created_at.isoformat(),
        "sent_at": quote.sent_at.isoformat() if quote.sent_at else None,
        "decided_at": quote.decided_at.isoformat() if quote.decided_at else None,
        "decided_by": quote.decided_by,
        "decision_note": quote.decision_note,
        "invoice_id": db.session.query(Invoice.id).filter_by(quote_id=quote.id).scalar(),
    }


@bp.get("/quotes")
@roles("boss", "customer")
def list_quotes():
    user = current_user()
    require_permission(user, "billing")
    query = Quote.query.filter_by(company_id=user.company_id)
    if user.role == "customer":
        query = query.filter(Quote.customer_id == user.customer_id, Quote.status.in_(QUOTE_VISIBLE))
    else:
        query = only(query, Quote.customer_id, "customer_id", "Customer")
    query = only(query, Quote.status, "status", "Status").order_by(Quote.id.desc())
    company = db.session.get(Company, user.company_id)
    return listing(query, "quotes", lambda quote: quote_out(quote, company))


@bp.post("/quotes")
@roles("boss")
def create_quote():
    user = current_user()
    company = db.get_or_404(Company, user.company_id)
    data = json_body()
    customer, job_id = check_job_and_customer(data, company.id)
    quote = Quote(company_id=company.id, customer_id=customer.id, job_id=job_id, number="", tax_percent=company.tax_percent, tax_label=company.tax_label, terms=company.invoice_terms, created_by=user.id, lines=[])
    quote.valid_until = iso_date(data, "valid_until", "Valid until")
    read_common(data, quote, company)
    quote.number = invoicing.take_number(company.id, "quote")
    db.session.add(quote)
    db.session.commit()
    return jsonify(quote=quote_out(quote, company)), 201


@bp.get("/quotes/<int:quote_id>")
@roles("boss", "customer")
def get_quote(quote_id):
    return jsonify(quote=quote_out(load(Quote, quote_id, current_user(), customer_sees=QUOTE_VISIBLE)))


@bp.patch("/quotes/<int:quote_id>")
@roles("boss")
def update_quote(quote_id):
    user = current_user()
    quote = load(Quote, quote_id, user)
    if quote.status != "Draft":
        raise ValidationError(_("Only a draft can be changed. Make a new quote instead."), 409)
    data = json_body()
    if "valid_until" in data:
        quote.valid_until = iso_date(data, "valid_until", "Valid until")
    read_common(data, quote, None)
    db.session.commit()
    return jsonify(quote=quote_out(quote))


@bp.delete("/quotes/<int:quote_id>")
@roles("boss")
def delete_quote(quote_id):
    quote = load(Quote, quote_id, current_user())
    if quote.status != "Draft":
        raise ValidationError(_("Only a draft can be deleted."), 409)
    db.session.delete(quote)
    db.session.commit()
    return jsonify(ok=True)


@bp.post("/quotes/<int:quote_id>/send")
@roles("boss")
def send_quote(quote_id):
    user = current_user()
    quote = load(Quote, quote_id, user)
    if quote.status != "Draft":
        raise ValidationError(_("This quote was already sent."), 409)
    if not quote.lines:
        raise ValidationError(_("Add at least one line"))
    quote.status = "Sent"
    quote.sent_at = utcnow()
    audit.record("quote_sent", user=user, detail=quote.number)
    for person in customer_users(quote.customer_id):
        notify(person.id, N_("Quotation awaiting your approval"), N_("{number} is ready to look at."), "info", (), number=quote.number)
    db.session.commit()
    return jsonify(quote=quote_out(quote))


@bp.post("/quotes/<int:quote_id>/decision")
@roles("boss", "customer")
def decide_quote(quote_id):
    user = current_user()
    require_permission(user, "approve")
    quote = load(Quote, quote_id, user, customer_sees=QUOTE_VISIBLE)
    if quote.status != "Sent":
        raise ValidationError(_("This quote has already been answered."), 409)
    if invoicing.quote_display_status(quote, today(quote.company_id)) == "Expired":
        raise ValidationError(_("This quote has expired. Ask for a new one."), 410)
    data = json_body()
    decision = choice(data, "decision", ("approve", "reject"), "Decision")
    if not decision:
        raise ValidationError(_("{label} is required", label=_("Decision")))
    name = text(data, "name", N_("Your name"), required=True, max_length=120)
    quote.status = "Approved" if decision == "approve" else "Rejected"
    quote.decided_at = utcnow()
    # A manager entering the answer on the customer's behalf is noted as such.
    quote.decided_by = name if user.role == "customer" else f"{name} ({user.name})"
    quote.decision_note = text(data, "note", N_("Note"), max_length=300)
    audit.record("quote_decided", user=user, detail=f"{quote.number} {quote.status}")
    notify_bosses(quote.company_id, N_("Quotation answered"), N_("{number} was {status} by {name}."), "info", ("status",), number=quote.number, status=quote.status, name=name)
    db.session.commit()
    return jsonify(quote=quote_out(quote))


@bp.get("/quotes/<int:quote_id>/pdf")
@roles("boss", "customer")
@limited("pdf", "PDF_RATE_LIMIT")
def quote_document(quote_id):
    quote = load(Quote, quote_id, current_user(), customer_sees=QUOTE_VISIBLE)
    return pdf_response(invoicing.quote_pdf(quote), quote.number)


@bp.post("/quotes/<int:quote_id>/invoice")
@roles("boss")
def invoice_from_quote(quote_id):
    user = current_user()
    quote = load(Quote, quote_id, user)
    if quote.status != "Approved":
        raise ValidationError(_("Only an approved quote can be invoiced."), 409)
    if Invoice.query.filter_by(quote_id=quote.id).first():
        raise ValidationError(_("This quote already has an invoice."), 409)
    company = db.session.get(Company, quote.company_id)
    invoice = Invoice(
        company_id=company.id, customer_id=quote.customer_id, job_id=quote.job_id, quote_id=quote.id, lines=list(quote.lines),
        discount_cents=quote.discount_cents, tax_percent=quote.tax_percent, tax_label=quote.tax_label,
        terms=quote.terms, payment_instructions=company.payment_instructions, created_by=user.id,
    )
    db.session.add(invoice)
    db.session.commit()
    return jsonify(invoice=invoice_out(invoice, company)), 201


# ---------- Invoices ----------

INVOICE_VISIBLE = ("Issued",)


def invoice_out(invoice, company=None, paid=None):
    company = company or db.session.get(Company, invoice.company_id)
    if paid is None:
        paid = invoicing.payment_sums([invoice.id]).get(invoice.id, 0)
    sums = invoicing.totals(invoice)
    payments = InvoicePayment.query.filter_by(invoice_id=invoice.id).order_by(InvoicePayment.id).all()
    reversed_ids = {payment.reverses_id for payment in payments if payment.reverses_id}
    return {
        "id": invoice.id,
        "number": invoice.number,
        "status": invoice.status,
        "payment_status": invoicing.payment_status(invoice, paid, today(invoice.company_id)),
        "customer_id": invoice.customer_id,
        "customer_name": invoicing.customer_name(invoice.customer_id),
        "job_id": invoice.job_id,
        "quote_id": invoice.quote_id,
        "lines": invoicing.lines_out(invoice),
        **sums,
        "tax_percent": float(invoice.tax_percent or 0),
        "tax_label": invoice.tax_label,
        "currency": company.currency,
        "mpesa": invoice.status == "Issued" and mpesa.available(invoice.company_id),
        "paid_cents": paid,
        "balance_cents": max(0, sums["total_cents"] - paid) if invoice.status == "Issued" else 0,
        "due_on": invoice.due_on.isoformat() if invoice.due_on else None,
        "terms": invoice.terms,
        "payment_instructions": invoice.payment_instructions,
        "created_at": invoice.created_at.isoformat(),
        "issued_at": invoice.issued_at.isoformat() if invoice.issued_at else None,
        "void_reason": invoice.void_reason,
        "payments": [payment_out(payment, payment.id in reversed_ids) for payment in payments],
    }


def payment_out(payment, reversed_already):
    return {
        "id": payment.id,
        "kind": payment.kind,
        "amount_cents": payment.amount_cents,
        "method": payment.method,
        "reference": payment.reference,
        "paid_on": payment.paid_on.isoformat(),
        "note": payment.note,
        "recorded_by": payment.recorded_by_name,
        "created_at": payment.created_at.isoformat(),
        "reversed": reversed_already,
    }


@bp.get("/invoices")
@roles("boss", "customer")
def list_invoices():
    user = current_user()
    require_permission(user, "billing")
    query = Invoice.query.filter_by(company_id=user.company_id)
    if user.role == "customer":
        query = query.filter(Invoice.customer_id == user.customer_id, Invoice.status.in_(INVOICE_VISIBLE))
    else:
        query = only(query, Invoice.customer_id, "customer_id", "Customer")
    query = only(query, Invoice.status, "status", "Status").order_by(Invoice.id.desc())
    company = db.session.get(Company, user.company_id)

    def prepare(rows):
        return invoicing.payment_sums([row.id for row in rows])

    return listing(query, "invoices", lambda invoice, paid: invoice_out(invoice, company, paid.get(invoice.id, 0)), prepare)


@bp.post("/invoices")
@roles("boss")
def create_invoice():
    user = current_user()
    company = db.get_or_404(Company, user.company_id)
    data = json_body()
    customer, job_id = check_job_and_customer(data, company.id)
    invoice = Invoice(company_id=company.id, customer_id=customer.id, job_id=job_id, tax_percent=company.tax_percent, tax_label=company.tax_label, terms=company.invoice_terms, payment_instructions=company.payment_instructions, created_by=user.id, lines=[])
    invoice.due_on = iso_date(data, "due_on", "Due date")
    read_common(data, invoice, company)
    db.session.add(invoice)
    db.session.commit()
    return jsonify(invoice=invoice_out(invoice, company)), 201


@bp.get("/invoices/<int:invoice_id>")
@roles("boss", "customer")
def get_invoice(invoice_id):
    return jsonify(invoice=invoice_out(load(Invoice, invoice_id, current_user(), customer_sees=INVOICE_VISIBLE)))


@bp.patch("/invoices/<int:invoice_id>")
@roles("boss")
def update_invoice(invoice_id):
    invoice = load(Invoice, invoice_id, current_user())
    if invoice.status != "Draft":
        raise ValidationError(_("An issued invoice can't be changed. Void it and make a new one."), 409)
    data = json_body()
    if "due_on" in data:
        invoice.due_on = iso_date(data, "due_on", "Due date")
    if "payment_instructions" in data:
        invoice.payment_instructions = text(data, "payment_instructions", N_("How to pay"), max_length=1000)
    read_common(data, invoice, None)
    db.session.commit()
    return jsonify(invoice=invoice_out(invoice))


@bp.delete("/invoices/<int:invoice_id>")
@roles("boss")
def delete_invoice(invoice_id):
    invoice = load(Invoice, invoice_id, current_user())
    if invoice.status != "Draft":
        raise ValidationError(_("Only a draft can be deleted. Void an issued invoice instead."), 409)
    db.session.delete(invoice)
    db.session.commit()
    return jsonify(ok=True)


@bp.post("/invoices/<int:invoice_id>/issue")
@roles("boss")
def issue_invoice(invoice_id):
    user = current_user()
    invoice = load(Invoice, invoice_id, user)
    if invoice.status != "Draft":
        raise ValidationError(_("This invoice was already issued."), 409)
    if not invoice.lines or invoicing.totals(invoice)["total_cents"] <= 0:
        raise ValidationError(_("An invoice needs at least one line and a total above zero"))
    invoice.number = invoicing.take_number(invoice.company_id, "invoice")
    invoice.status = "Issued"
    invoice.issued_at = utcnow()
    audit.record("invoice_issued", user=user, detail=invoice.number)
    for person in customer_users(invoice.customer_id):
        notify(person.id, N_("New invoice"), N_("Invoice {number} was issued."), "info", (), number=invoice.number)
    db.session.commit()
    return jsonify(invoice=invoice_out(invoice))


@bp.post("/invoices/<int:invoice_id>/void")
@roles("boss")
def void_invoice(invoice_id):
    user = current_user()
    invoice = load(Invoice, invoice_id, user)
    if invoice.status != "Issued":
        raise ValidationError(_("Only an issued invoice can be voided."), 409)
    if invoicing.payment_sums([invoice.id]).get(invoice.id, 0) != 0:
        raise ValidationError(_("Reverse the payments on this invoice first."), 409)
    invoice.status = "Void"
    invoice.voided_at = utcnow()
    invoice.void_reason = text(json_body(), "reason", N_("Reason"), required=True, max_length=300)
    audit.record("invoice_voided", user=user, detail=invoice.number)
    db.session.commit()
    return jsonify(invoice=invoice_out(invoice))


@bp.get("/invoices/<int:invoice_id>/pdf")
@roles("boss", "customer")
@limited("pdf", "PDF_RATE_LIMIT")
def invoice_document(invoice_id):
    invoice = load(Invoice, invoice_id, current_user(), customer_sees=INVOICE_VISIBLE)
    return pdf_response(invoicing.invoice_pdf(invoice), invoice.number or "draft")


# ---------- Payments ----------


@bp.post("/invoices/<int:invoice_id>/payments")
@roles("boss")
def record_payment(invoice_id):
    user = current_user()
    # Locked: two people recording at once can't both fit into the same balance.
    invoice = Invoice.query.filter_by(id=invoice_id, company_id=user.company_id).with_for_update().first()
    if not invoice:
        not_found()
    if invoice.status != "Issued":
        raise ValidationError(_("Payments can only be recorded on an issued invoice."), 409)
    data = json_body()
    cents = money(data, "amount", "Amount")
    if not cents:
        raise ValidationError(_("{label} must be more than 0", label=_("Amount")))
    paid = invoicing.payment_sums([invoice.id]).get(invoice.id, 0)
    balance = invoicing.totals(invoice)["total_cents"] - paid
    if cents > balance:
        raise ValidationError(_("That is more than the balance still owed."), 409)
    method = choice(data, "method", PAYMENT_METHODS, "Method")
    if not method:
        raise ValidationError(_("{label} is required", label=_("Method")))
    reference = text(data, "reference", N_("Reference"), max_length=80)
    # The same receipt number (an M-Pesa code, a bank slip) can't be entered twice on one invoice.
    if reference and InvoicePayment.query.filter_by(invoice_id=invoice.id, reference=reference, kind="payment").first():
        raise ValidationError(_("This reference was already recorded."), 409)
    paid_on = iso_date(data, "paid_on", "Date") or today(invoice.company_id)
    if paid_on > today(invoice.company_id):
        raise ValidationError(_("The date can't be in the future"))
    payment = InvoicePayment(company_id=invoice.company_id, invoice_id=invoice.id, amount_cents=cents, method=method, reference=reference, paid_on=paid_on, note=text(data, "note", N_("Note"), max_length=200), recorded_by=user.id, recorded_by_name=user.name)
    db.session.add(payment)
    audit.record("payment_recorded", user=user, detail=f"{invoice.number} {cents}")
    for person in customer_users(invoice.customer_id):
        notify(person.id, N_("Payment received"), N_("Thank you: a payment on invoice {number} was recorded."), "info", (), number=invoice.number)
    db.session.commit()
    return jsonify(invoice=invoice_out(invoice)), 201


@bp.post("/payments/<int:payment_id>/reverse")
@roles("boss")
def reverse_payment(payment_id):
    user = current_user()
    payment = InvoicePayment.query.filter_by(id=payment_id, company_id=user.company_id, kind="payment").first()
    if not payment:
        not_found()
    if InvoicePayment.query.filter_by(reverses_id=payment.id).first():
        raise ValidationError(_("This payment was already reversed."), 409)
    reason = text(json_body(), "reason", N_("Reason"), required=True, max_length=200)
    db.session.add(InvoicePayment(company_id=payment.company_id, invoice_id=payment.invoice_id, amount_cents=payment.amount_cents, kind="reversal", reverses_id=payment.id, method=payment.method, reference=payment.reference, paid_on=today(payment.company_id), note=reason, recorded_by=user.id, recorded_by_name=user.name))
    audit.record("payment_reversed", user=user, detail=f"{payment.invoice_id} {payment.amount_cents}")
    db.session.commit()
    return jsonify(invoice=invoice_out(db.session.get(Invoice, payment.invoice_id)))


@bp.get("/payments/<int:payment_id>/receipt")
@roles("boss", "customer")
@limited("pdf", "PDF_RATE_LIMIT")
def receipt(payment_id):
    user = current_user()
    require_permission(user, "billing")
    payment = InvoicePayment.query.filter_by(id=payment_id, company_id=user.company_id, kind="payment").first()
    if not payment:
        not_found()
    invoice = db.session.get(Invoice, payment.invoice_id)
    if user.role == "customer" and invoice.customer_id != user.customer_id:
        not_found()
    return pdf_response(invoicing.receipt_pdf(payment), f"receipt-{invoice.number}-{payment.id}")
