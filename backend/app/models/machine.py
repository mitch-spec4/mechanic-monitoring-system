from app import db


class Machine(db.Model):
    __table_args__ = (db.UniqueConstraint("company_id", "serial_no", name="uq_machine_company_serial"),)

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    model = db.Column(db.String(100))
    serial_no = db.Column(db.String(120), nullable=False)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    status = db.Column(db.String(40), nullable=False, default="Operational")
    # What kind of equipment it is (Generator, Pump...), who made it, where it is and since when.
    equipment_type = db.Column(db.String(80), index=True)
    manufacturer = db.Column(db.String(100))
    site_id = db.Column(db.Integer, db.ForeignKey("site.id"), nullable=True, index=True)
    installed_on = db.Column(db.Date)
    # How much the business depends on it, when it went into service, its warranty and its service contract.
    criticality = db.Column(db.String(10), nullable=False, default="Medium", server_default="Medium")
    commissioned_on = db.Column(db.Date)
    warranty_until = db.Column(db.Date)
    warranty_details = db.Column(db.String(300))
    contract_name = db.Column(db.String(120))
    contract_ends_on = db.Column(db.Date)
    # The end dates the managers were last reminded about, so each date is reminded once.
    warranty_reminded_for = db.Column(db.Date)
    contract_reminded_for = db.Column(db.Date)
    notes = db.Column(db.Text)
    # Custom fields' values ({field id: value}).
    custom = db.Column(db.JSON, nullable=False, default=dict, server_default="{}")
    # Branches: the branch it belongs to (empty: the default branch).
    branch_id = db.Column(db.Integer, db.ForeignKey("branch.id"), nullable=True, index=True)
