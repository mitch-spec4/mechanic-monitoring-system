"""Text messages: managers switch them on and see the month's use; customers can opt out."""
from flask import Blueprint, jsonify

from app import db
from app.models.company import Company
from app.models.customer import Customer
from app.services.billing import require_feature
from app.services.sms import usage_out
from app.utils.auth import current_user, roles
from app.utils.validation import ValidationError, json_body
from app.i18n import _

bp = Blueprint("sms", __name__)


def flag(data, key):
    if not isinstance(data.get(key), bool):
        raise ValidationError(_("{label} must be one of: {options}", label=key, options="true, false"))
    return data[key]


@bp.get("")
@roles("boss")
def usage():
    user = current_user()
    require_feature(user.company_id, "sms")
    return jsonify(sms=usage_out(db.session.get(Company, user.company_id)))


@bp.patch("")
@roles("boss")
def settings():
    """{enabled}: whether customers get text messages."""
    user = current_user()
    require_feature(user.company_id, "sms")
    company = db.session.get(Company, user.company_id)
    company.sms_enabled = flag(json_body(), "enabled")
    db.session.commit()
    return jsonify(sms=usage_out(company))


@bp.patch("/opt-out")
@roles("customer")
def opt_out():
    """{opt_out}: a customer stops (or starts again) getting text messages."""
    user = current_user()
    customer = Customer.query.filter_by(id=user.customer_id, company_id=user.company_id).first_or_404()
    customer.sms_opt_out = flag(json_body(), "opt_out")
    db.session.commit()
    return jsonify(opt_out=customer.sms_opt_out)
