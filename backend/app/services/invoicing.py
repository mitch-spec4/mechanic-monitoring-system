"""Quotations and invoices: the sums, the numbers, the states, and the PDFs.

Money is whole cents. A line is {description, quantity, unit_cents}; its total is quantity x unit,
rounded to the cent. The discount comes off the subtotal, then the tax rate is applied to what is
left. Payments are only ever added (see InvoicePayment): what is paid is the sum of the rows.
"""
import io
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, update

from app import db
from app.i18n import _, local_time
from app.models.company import Company
from app.models.customer import Customer
from app.models.invoicing import Invoice, InvoicePayment, Quote
from app.services.insights_export import amount
from app.services.report_pdf import ACCENT, INK, LINE, MUTED, Report, clean, company_logo
from app.utils.time import utcnow
from app.utils.validation import MAX_MONEY_CENTS, ValidationError, money, text

MAX_LINES = 50
CENT = Decimal(1)


def read_lines(data):
    """The lines a manager typed: description, quantity and unit_price ("1500" or "1500.50")."""
    raw = data.get("lines")
    if not isinstance(raw, list) or not raw:
        raise ValidationError(_("Add at least one line"))
    if len(raw) > MAX_LINES:
        raise ValidationError(_("At most {count} lines", count=MAX_LINES))
    lines = []
    for line in raw:
        if not isinstance(line, dict):
            raise ValidationError(_("Each line needs a description, quantity and price"))
        description = text(line, "description", "Description", required=True, max_length=200)
        try:
            quantity = Decimal(str(line.get("quantity", "1")).strip())
        except Exception:
            raise ValidationError(_("{label} must be a number", label=_("Quantity"))) from None
        if not quantity.is_finite() or quantity <= 0 or quantity > 100000 or quantity != quantity.quantize(Decimal("0.01")):
            raise ValidationError(_("{label} must be more than 0, with at most two decimals", label=_("Quantity")))
        unit = money(line, "unit_price", "Price")
        if unit is None:
            raise ValidationError(_("{label} is required", label=_("Price")))
        lines.append({"description": description, "quantity": str(quantity.quantize(Decimal("0.01")).normalize()), "unit_cents": unit})
    return lines


def line_total(line):
    return int((Decimal(line["quantity"]) * line["unit_cents"]).quantize(CENT, rounding=ROUND_HALF_UP))


def totals(document):
    """subtotal, discount, tax and total of a quote or an invoice, in cents."""
    subtotal = sum(line_total(line) for line in document.lines)
    discount = min(document.discount_cents or 0, subtotal)
    taxable = subtotal - discount
    tax = int((Decimal(taxable) * Decimal(document.tax_percent or 0) / 100).quantize(CENT, rounding=ROUND_HALF_UP))
    return {"subtotal_cents": subtotal, "discount_cents": discount, "tax_cents": tax, "total_cents": taxable + tax}


def check_amounts(document):
    if totals(document)["total_cents"] > MAX_MONEY_CENTS:
        raise ValidationError(_("The total is too large"))
    if (document.discount_cents or 0) > totals(document)["subtotal_cents"]:
        raise ValidationError(_("The discount can't be more than the lines add up to"))


def take_number(company_id, kind):
    """The next number for 'quote' or 'invoice' ("INV-0007"). One UPDATE ... RETURNING, so two
    requests at once can't get the same number, and a rolled-back request gives its number back."""
    column = Company.next_quote_no if kind == "quote" else Company.next_invoice_no
    field = "next_quote_no" if kind == "quote" else "next_invoice_no"
    after = db.session.execute(update(Company).where(Company.id == company_id).values(**{field: column + 1}).returning(column)).scalar_one()
    return f"{'QUO' if kind == 'quote' else 'INV'}-{after - 1:04d}"


def payment_sums(invoice_ids):
    """{invoice id: cents paid so far} (payments minus reversals)."""
    if not invoice_ids:
        return {}
    rows = (
        db.session.query(InvoicePayment.invoice_id, InvoicePayment.kind, func.sum(InvoicePayment.amount_cents))
        .filter(InvoicePayment.invoice_id.in_(invoice_ids))
        .group_by(InvoicePayment.invoice_id, InvoicePayment.kind)
        .all()
    )
    paid = {}
    for invoice_id, kind, cents in rows:
        paid[invoice_id] = paid.get(invoice_id, 0) + (cents if kind == "payment" else -cents)
    return paid


def payment_status(invoice, paid, today):
    if invoice.status == "Void":
        return "Void"
    if invoice.status == "Draft":
        return "Draft"
    total = totals(invoice)["total_cents"]
    if paid >= total:
        return "Paid"
    if invoice.due_on and invoice.due_on < today:
        return "Overdue"
    return "Partly paid" if paid > 0 else "Unpaid"


def quote_display_status(quote, today):
    if quote.status == "Sent" and quote.valid_until and quote.valid_until < today:
        return "Expired"
    return quote.status


def day(value):
    """A calendar date as printed on documents: 01 Dec 2026."""
    return value.strftime("%d %b %Y")


def lines_out(document):
    return [{**line, "total_cents": line_total(line)} for line in document.lines]


def customer_name(customer_id):
    customer = db.session.get(Customer, customer_id)
    return customer.name if customer else ""


# ---------- PDFs ----------


def _money_row(pdf, label, cents, currency, bold=False):
    pdf.set_font("Helvetica", "B" if bold else "", 10)
    pdf.set_text_color(*INK)
    pdf.cell(130, 6, clean(label), align="R")
    pdf.cell(0, 6, clean(amount(cents, currency)), align="R", new_x="LMARGIN", new_y="NEXT")


def _document_pdf(company, customer, title, number, rows, document, extra=None, notes=()):
    pdf = Report(company.name, number, title, logo=company_logo(company))
    pdf.alias_nb_pages()
    pdf.add_page()
    pdf.section(_("Customer"))
    pdf.pairs([(_("Customer"), customer.name if customer else ""), (_("Email"), customer.email if customer else ""), (_("Phone"), customer.phone if customer else "")])
    pdf.section(title)
    pdf.pairs(rows)
    pdf.section(_("Items"))
    pdf.set_font("Helvetica", "B", 9)
    pdf.set_text_color(*MUTED)
    pdf.cell(100, 6, _("Description"))
    pdf.cell(20, 6, _("Qty"), align="R")
    pdf.cell(30, 6, _("Price"), align="R")
    pdf.cell(0, 6, _("Total"), align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_draw_color(*LINE)
    pdf.line(16, pdf.get_y(), 194, pdf.get_y())
    for line in document.lines:
        pdf.set_font("Helvetica", "", 10)
        pdf.set_text_color(*INK)
        pdf.cell(100, 6.5, clean(line["description"])[:60])
        pdf.cell(20, 6.5, clean(line["quantity"]), align="R")
        pdf.cell(30, 6.5, clean(amount(line["unit_cents"], company.currency)), align="R")
        pdf.cell(0, 6.5, clean(amount(line_total(line), company.currency)), align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    sums = totals(document)
    _money_row(pdf, _("Subtotal"), sums["subtotal_cents"], company.currency)
    if sums["discount_cents"]:
        _money_row(pdf, _("Discount"), -sums["discount_cents"], company.currency)
    if sums["tax_cents"]:
        _money_row(pdf, f"{document.tax_label} ({Decimal(document.tax_percent):f}%)", sums["tax_cents"], company.currency)
    _money_row(pdf, _("Total"), sums["total_cents"], company.currency, bold=True)
    for label, value in extra or ():
        _money_row(pdf, label, value, company.currency, bold=label == _("Balance due"))
    for heading, body in notes:
        if body:
            pdf.section(heading)
            pdf.body(body)
    return bytes(pdf.output())


def quote_pdf(quote):
    company = db.session.get(Company, quote.company_id)
    customer = db.session.get(Customer, quote.customer_id)
    rows = [(_("Quote"), quote.number), (_("Date"), local_time(quote.created_at, with_time=False))]
    if quote.valid_until:
        rows.append((_("Valid until"), day(quote.valid_until)))
    return _document_pdf(company, customer, _("Quotation"), quote.number, rows, quote, notes=[(_("Terms"), quote.terms)])


def invoice_pdf(invoice):
    company = db.session.get(Company, invoice.company_id)
    customer = db.session.get(Customer, invoice.customer_id)
    paid = payment_sums([invoice.id]).get(invoice.id, 0)
    rows = [(_("Invoice"), invoice.number or _("Draft")), (_("Date"), local_time(invoice.issued_at or invoice.created_at, with_time=False))]
    if invoice.due_on:
        rows.append((_("Due"), day(invoice.due_on)))
    extra = []
    if invoice.status == "Issued":
        extra = [(_("Paid"), paid), (_("Balance due"), max(0, totals(invoice)["total_cents"] - paid))]
    notes = [(_("How to pay"), invoice.payment_instructions), (_("Terms"), invoice.terms)]
    return _document_pdf(company, customer, _("Invoice"), invoice.number or _("Draft"), rows, invoice, extra, notes)


def receipt_pdf(payment):
    invoice = db.session.get(Invoice, payment.invoice_id)
    company = db.session.get(Company, invoice.company_id)
    customer = db.session.get(Customer, invoice.customer_id)
    pdf = Report(company.name, f"{invoice.number}", _("Receipt"), logo=company_logo(company))
    pdf.alias_nb_pages()
    pdf.add_page()
    pdf.section(_("Receipt"))
    pdf.pairs(
        [
            (_("Customer"), customer.name if customer else ""),
            (_("Invoice"), invoice.number),
            (_("Received"), amount(payment.amount_cents, company.currency)),
            (_("Method"), _(payment.method)),
            (_("Date"), day(payment.paid_on)),
            (_("Reference"), payment.reference),
        ]
    )
    return bytes(pdf.output())
