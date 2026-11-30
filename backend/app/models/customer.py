from app import db


class Customer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    email = db.Column(db.String(160), nullable=False)
    phone = db.Column(db.String(50))
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)
    # Custom fields' values ({field id: value}).
    custom = db.Column(db.JSON, nullable=False, default=dict, server_default="{}")
    # Branches: the branch it belongs to (empty: the default branch).
    branch_id = db.Column(db.Integer, db.ForeignKey("branch.id"), nullable=True, index=True)
    # The customer asked not to get text messages.
    sms_opt_out = db.Column(db.Boolean, nullable=False, default=False, server_default="0")
