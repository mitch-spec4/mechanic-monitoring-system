"""The customer's "How did we do?" page: no sign-in, reached by the one-time link in their email."""
from flask import Blueprint, jsonify

from app import db
from app.models.company import Company
from app.models.job import Job
from app.models.review import Review
from app.models.service_record import ServiceRecord
from app.models.user import User
from app.services import rate_limit
from app.services.feedback import HIGH_RATING, find_request, review_received
from app.utils.time import utcnow
from app.utils.validation import ValidationError, integer, json_body, text
from app.i18n import _

bp = Blueprint("feedback", __name__)


def usable_request(token):
    """The request behind a link, refusing unknown and expired ones (the same answer for both,
    and limited per address so links can't be guessed)."""
    key = f"feedback-ip:{rate_limit.client_ip()}"
    rate_limit.check(key, setting="FEEDBACK_RATE_LIMIT")
    request = find_request(token)
    if not request:
        rate_limit.record(key)
        raise ValidationError(_("This link isn't valid. Ask the company for a new one."), 404)
    if not request.answered_at and request.expires_at and request.expires_at < utcnow():
        raise ValidationError(_("This link has expired. Ask the company for a new one."), 410)
    return request


def page_out(request):
    company = db.session.get(Company, request.company_id)
    job = db.session.get(Job, request.job_id)
    record = db.session.get(ServiceRecord, request.service_record_id)
    technician = db.session.get(User, record.mechanic_id) if record and record.mechanic_id else None
    review = db.session.get(Review, request.review_id) if request.review_id else None
    answered = request.answered_at is not None
    return {
        "company": company.name,
        "job": job.title,
        "completed_at": record.service_date.isoformat() if record and record.service_date else None,
        # First name only: the customer met them, the page shouldn't say more.
        "technician": technician.name.split()[0] if technician and technician.name else None,
        "answered": answered,
        "rating": review.rating if review else None,
        # Shown to happy customers, to leave a public review too.
        "review_link": company.review_link if answered and review and review.rating >= HIGH_RATING else None,
    }


@bp.get("/<token>")
def show(token):
    return jsonify(feedback=page_out(usable_request(token)))


@bp.post("/<token>")
def answer(token):
    request = usable_request(token)
    if request.answered_at:
        raise ValidationError(_("Thanks, you've already rated this job."), 409)
    data = json_body()
    rating = integer(data, "rating", "Rating", required=True, minimum=1, maximum=5)
    comment = text(data, "comment", "Comment", max_length=2000)
    record = db.session.get(ServiceRecord, request.service_record_id)
    if Review.query.filter_by(service_record_id=record.id).first():
        request.answered_at = utcnow()
        db.session.commit()
        raise ValidationError(_("Thanks, you've already rated this job."), 409)
    review = Review(
        customer_id=request.customer_id,
        mechanic_id=record.mechanic_id,
        machine_id=record.machine_id,
        company_id=request.company_id,
        service_record_id=record.id,
        rating=rating,
        comment=comment,
    )
    db.session.add(review)
    db.session.flush()
    review_received(review)
    db.session.commit()
    return jsonify(feedback=page_out(request))
