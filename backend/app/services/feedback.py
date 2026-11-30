"""Customer feedback after a completed job.

Completing a job with equipment and a customer who has an email address queues a "How did we do?"
email. It goes out once the company's delay has passed (at once for 0 days, else with the daily
run) and holds a one-time link: the customer rates the work 1-5 and comments without signing in.
Happy customers (4 or 5) are shown the company's public review page; a low rating (1 or 2) alerts
the managers. Ratings made in the app go through the same `review_received`.
"""
import hashlib
import secrets
from datetime import timedelta

from app import db
from app.models.company import Company
from app.models.customer import Customer
from app.models.job import Job
from app.models.review import FeedbackRequest, Review
from app.models.service_record import ServiceRecord
from app.models.user import User
from app.services.email import app_link, layout, send_email
from app.services.notifications import notify, notify_bosses
from app.utils.time import utcnow
from app.i18n import N_, _, local_time, speaking

HIGH_RATING = 4
LOW_RATING = 2
LINK_DAYS = 30
MAX_DELAY_DAYS = 14


def hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def queue_feedback(job, now=None):
    """Called when a job is completed: queue (or send, with no delay) its feedback email."""
    now = now or utcnow()
    company = db.session.get(Company, job.company_id)
    if not company or not company.feedback_enabled or not job.customer_id or not job.machine_id:
        return None
    customer = db.session.get(Customer, job.customer_id)
    if not customer or not (customer.email or "").strip():
        return None
    if FeedbackRequest.query.filter_by(job_id=job.id).first():
        return None
    db.session.flush()
    record = ServiceRecord.query.filter_by(job_id=job.id).first()
    if not record or Review.query.filter_by(service_record_id=record.id).first():
        return None
    request = FeedbackRequest(
        company_id=job.company_id,
        job_id=job.id,
        customer_id=customer.id,
        service_record_id=record.id,
        email=customer.email.strip(),
        send_after=now + timedelta(days=company.feedback_delay_days),
    )
    db.session.add(request)
    if company.feedback_delay_days == 0:
        send_request(request, now)
    return request


def customer_language(request, company):
    person = User.query.filter_by(customer_id=request.customer_id, role="customer", removed_at=None).first()
    return person.language if person and person.language else company.language


def send_request(request, now=None):
    now = now or utcnow()
    company = db.session.get(Company, request.company_id)
    job = db.session.get(Job, request.job_id)
    token = secrets.token_urlsafe(32)
    request.token_hash = hash_token(token)
    request.sent_at = now
    request.expires_at = now + timedelta(days=LINK_DAYS)
    link = app_link(f"/feedback/{token}")
    with speaking(customer_language(request, company)):
        title = _("How did we do?")
        paragraphs = [
            _("{company} completed {job} on {date}.", company=company.name, job=job.title, date=local_time(request.created_at, company.timezone, with_time=False)),
            _("Tell us how it went: rate the work from 1 to 5. It takes a minute, and no sign-in is needed."),
        ]
        label = _("Rate the work")
        footer = _("This link works once and for {days} days.", days=LINK_DAYS)
        send_email(
            request.email,
            _("{company}: how did we do?", company=company.name),
            "\n\n".join([*paragraphs, f"{label}: {link}", footer]),
            layout(title, paragraphs, (label, link), footer),
            company_id=company.id,
        )
    return token


def send_due_feedback(now=None):
    """The daily run: feedback emails whose delay has passed."""
    now = now or utcnow()
    sent = 0
    for request in FeedbackRequest.query.filter(FeedbackRequest.sent_at.is_(None), FeedbackRequest.send_after <= now).all():
        send_request(request, now)
        sent += 1
    return {"feedback_requests": sent}


def find_request(token):
    """The request a link belongs to, or None (unknown, or never sent)."""
    if not token or len(token) > 200:
        return None
    return FeedbackRequest.query.filter_by(token_hash=hash_token(token)).first()


def review_received(review):
    """Tell the technician and managers; a low rating alerts the managers, by email too. Marks the
    job's feedback request answered, so a rating made in the app isn't asked for again."""
    notify(review.mechanic_id, N_("New customer review"), N_("You received a {rating}/5 review."), "review", rating=review.rating)
    request = FeedbackRequest.query.filter_by(service_record_id=review.service_record_id).first()
    if request and not request.answered_at:
        request.answered_at = utcnow()
        request.review_id = review.id
    if review.rating > LOW_RATING:
        notify_bosses(review.company_id, N_("New customer review"), N_("A customer rated a completed service {rating}/5."), "review", rating=review.rating)
        return
    alert_low_rating(review)


def alert_low_rating(review):
    company = db.session.get(Company, review.company_id)
    customer = db.session.get(Customer, review.customer_id)
    record = db.session.get(ServiceRecord, review.service_record_id)
    job = db.session.get(Job, record.job_id) if record and record.job_id else None
    what = job.title if job else (record.service_type if record else "")
    if job:
        from app.services.automations import fire

        fire("low_rating", review.company_id, job=job)
    link = app_link("/")
    for boss in User.query.filter_by(company_id=review.company_id, role="boss", removed_at=None).all():
        with speaking(boss.language):
            values = {"customer": customer.name if customer else "", "rating": review.rating, "job": what}
            notify(boss.id, N_("Low rating"), N_("{customer} rated {job} {rating}/5. Get in touch with them soon."), "review", **values)
            paragraphs = [_("{customer} rated {job} {rating}/5. Get in touch with them soon.", **values)]
            if review.comment:
                paragraphs.append(_("Their comment: {comment}", comment=review.comment))
            label = _("Open MechanicPro")
            send_email(
                boss.email,
                _("Low rating from {customer}", customer=values["customer"]),
                "\n\n".join([*paragraphs, f"{label}: {link}"]),
                layout(_("Low rating"), paragraphs, (label, link)),
                company_id=company.id,
            )
