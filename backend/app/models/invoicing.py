from app import db
from app.utils.time import utcnow


class Quote(db.Model):
    """An offer of work and price to a customer. Lines are [{description, quantity, unit_cents}]."""

    __table_args__ = (db.UniqueConstraint("company_id", "number", name="uq_quote_company_number"),)

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False, index=True)
    job_id = db.Column(db.Integer, db.ForeignKey("job.id"), nullable=True, index=True)
    number = db.Column(db.String(20), nullable=False)
    # Draft (only the company sees it), Sent, Approved, Rejected. "Expired" is worked out from valid_until.
    status = db.Column(db.String(10), nullable=False, default="Draft", server_default="Draft")
    lines = db.Column(db.JSON, nullable=False, default=list)
    discount_cents = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    # The tax rate is copied from the company's settings when the quote is made, so later changes don't move it.
    tax_percent = db.Column(db.Numeric(5, 2), nullable=False, default=0, server_default="0")
    tax_label = db.Column(db.String(20), nullable=False, default="Tax", server_default="Tax")
    valid_until = db.Column(db.Date)
    terms = db.Column(db.Text)
    created_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    sent_at = db.Column(db.DateTime)
    decided_at = db.Column(db.DateTime)
    # Who said yes or no (a name, as the customer typed it or the manager entered it) and why.
    decided_by = db.Column(db.String(120))
    decision_note = db.Column(db.String(300))


class Invoice(db.Model):
    """A bill. Draft until issued; once issued its lines, prices and number never change."""

    __table_args__ = (
        db.UniqueConstraint("company_id", "number", name="uq_invoice_company_number"),
        db.UniqueConstraint("quote_id", name="uq_invoice_quote"),
    )

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False, index=True)
    job_id = db.Column(db.Integer, db.ForeignKey("job.id"), nullable=True, index=True)
    quote_id = db.Column(db.Integer, db.ForeignKey("quote.id"), nullable=True)
    # Given when it is issued, so issued numbers have no gaps.
    number = db.Column(db.String(20))
    status = db.Column(db.String(10), nullable=False, default="Draft", server_default="Draft")  # Draft, Issued, Void
    lines = db.Column(db.JSON, nullable=False, default=list)
    discount_cents = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    tax_percent = db.Column(db.Numeric(5, 2), nullable=False, default=0, server_default="0")
    tax_label = db.Column(db.String(20), nullable=False, default="Tax", server_default="Tax")
    due_on = db.Column(db.Date)
    terms = db.Column(db.Text)
    payment_instructions = db.Column(db.Text)
    created_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    issued_at = db.Column(db.DateTime)
    voided_at = db.Column(db.DateTime)
    void_reason = db.Column(db.String(300))


class InvoicePayment(db.Model):
    """Money received against an invoice, recorded by someone at the company. Rows are never edited
    or deleted: a mistake is undone by a 'reversal' row that points at the payment it cancels."""

    __table_args__ = (db.UniqueConstraint("reverses_id", name="uq_invoice_payment_reverses"),)

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey("invoice.id"), nullable=False, index=True)
    amount_cents = db.Column(db.Integer, nullable=False)
    kind = db.Column(db.String(10), nullable=False, default="payment", server_default="payment")  # payment, reversal
    reverses_id = db.Column(db.Integer, db.ForeignKey("invoice_payment.id"), nullable=True)
    method = db.Column(db.String(20), nullable=False)
    reference = db.Column(db.String(80))
    paid_on = db.Column(db.Date, nullable=False)
    note = db.Column(db.String(200))
    recorded_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    recorded_by_name = db.Column(db.String(120))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
