from app import db
from app.utils.time import utcnow


class Branch(db.Model):
    """A part of a company (a town office, a depot). Technicians, customers, equipment and jobs
    belong to one; records without one count as the default branch's."""

    __table_args__ = (db.UniqueConstraint("company_id", "name", name="uq_branch_company_name"),)

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    name = db.Column(db.String(100), nullable=False)
    address = db.Column(db.String(200))
    is_default = db.Column(db.Boolean, nullable=False, default=False, server_default="0")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
