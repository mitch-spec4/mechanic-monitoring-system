"""Customer feedback: the "How did we do?" email, its one-time rating page, and what a rating does."""
import re
from datetime import timedelta

import pytest

from app import db
from app.models import Company, Notification, Review
from app.models.review import FeedbackRequest
from app.services.feedback import send_due_feedback
from app.utils.time import utcnow
from conftest import SIGNED


def boss(auth):
    return auth("boss@acme.test")


def mech(auth):
    return auth("mech@acme.test")


@pytest.fixture
def outbox(app):
    box = app.extensions["email"].outbox
    box.clear()
    return box


def settings(data, **values):
    company = db.session.get(Company, data["acme"])
    for key, value in values.items():
        setattr(company, key, value)
    db.session.commit()


def complete(client, auth, job_id):
    assert client.patch(f"/api/jobs/{job_id}", headers=mech(auth), json={"status": "In Progress"}).status_code == 200
    entry = client.get(f"/api/jobs/{job_id}", headers=mech(auth)).get_json()["job"]["entries"][-1]
    client.patch(f"/api/jobs/{job_id}/entries/{entry['id']}", headers=mech(auth), json={"work_done": "Fixed it"})
    response = client.patch(f"/api/jobs/{job_id}", headers=mech(auth), json={"status": "Completed", **SIGNED})
    assert response.status_code == 200, response.get_json()


def link_in(message):
    body = message.get_body(preferencelist=("plain",)).get_content()
    return re.search(r"/feedback/([A-Za-z0-9_-]+)", body).group(1)


def feedback_emails(outbox):
    return [message for message in outbox if "how did we do" in message["Subject"].lower()]


def test_completing_a_job_queues_feedback_for_the_daily_run(client, auth, data, outbox):
    complete(client, auth, data["job"])
    request = FeedbackRequest.query.one()
    assert request.email == "cust@acme.test" and request.sent_at is None
    assert feedback_emails(outbox) == []
    # The default is a day later: not yet, then sent.
    assert send_due_feedback()["feedback_requests"] == 0
    assert send_due_feedback(utcnow() + timedelta(days=1, minutes=1))["feedback_requests"] == 1
    assert len(feedback_emails(outbox)) == 1
    assert feedback_emails(outbox)[0]["To"] == "cust@acme.test"
    # Sent once.
    assert send_due_feedback(utcnow() + timedelta(days=2))["feedback_requests"] == 0


def test_no_delay_sends_at_once_and_switched_off_sends_nothing(client, auth, data, outbox):
    settings(data, feedback_delay_days=0)
    complete(client, auth, data["job"])
    assert len(feedback_emails(outbox)) == 1
    assert "Acme Service" in feedback_emails(outbox)[0]["Subject"]


def test_feedback_can_be_switched_off(client, auth, data, outbox):
    settings(data, feedback_enabled=False)
    complete(client, auth, data["job"])
    assert FeedbackRequest.query.count() == 0


def test_a_customer_without_email_gets_nothing(client, auth, data):
    from app.models import Customer

    db.session.get(Customer, data["acme_customer"]).email = ""
    db.session.commit()
    complete(client, auth, data["job"])
    assert FeedbackRequest.query.count() == 0


def sent_token(client, auth, data, outbox):
    settings(data, feedback_delay_days=0, review_link="https://g.page/r/acme-service/review")
    complete(client, auth, data["job"])
    return link_in(feedback_emails(outbox)[0])


def test_the_rating_page_needs_no_sign_in(client, auth, data, outbox):
    token = sent_token(client, auth, data, outbox)
    page = client.get(f"/api/feedback/{token}")
    assert page.status_code == 200
    feedback = page.get_json()["feedback"]
    assert feedback["company"] == "Acme Service" and feedback["job"] == "Fix generator"
    assert feedback["technician"] == "Mech" and feedback["answered"] is False
    # The public review link only shows after a high rating.
    assert feedback["review_link"] is None


def test_a_high_rating_shows_the_public_review_link(client, auth, data, outbox):
    token = sent_token(client, auth, data, outbox)
    response = client.post(f"/api/feedback/{token}", json={"rating": 5, "comment": "Quick and tidy"})
    assert response.status_code == 200, response.get_json()
    feedback = response.get_json()["feedback"]
    assert feedback["answered"] is True and feedback["rating"] == 5
    assert feedback["review_link"] == "https://g.page/r/acme-service/review"
    review = Review.query.filter(Review.comment == "Quick and tidy").one()
    assert review.mechanic_id == data["mechanic"] and review.customer_id == data["acme_customer"]
    assert Notification.query.filter_by(user_id=data["mechanic"], title="New customer review").count() == 1
    assert Notification.query.filter_by(title="Low rating").count() == 0


def test_a_low_rating_alerts_every_manager(client, auth, data, outbox):
    token = sent_token(client, auth, data, outbox)
    outbox.clear()
    response = client.post(f"/api/feedback/{token}", json={"rating": 1, "comment": "Still overheating"})
    assert response.get_json()["feedback"]["review_link"] is None
    alerts = Notification.query.filter_by(title="Low rating").all()
    assert {alert.user_id for alert in alerts} == {data["boss"], data["boss2"]}
    assert "Acme Customer rated Fix generator 1/5" in alerts[0].message
    emails = [message for message in outbox if "Low rating" in message["Subject"]]
    assert {message["To"] for message in emails} == {"boss@acme.test", "boss2@acme.test"}
    assert "Still overheating" in emails[0].get_body(preferencelist=("plain",)).get_content()


def test_a_link_works_once(client, auth, data, outbox):
    token = sent_token(client, auth, data, outbox)
    assert client.post(f"/api/feedback/{token}", json={"rating": 4}).status_code == 200
    assert client.post(f"/api/feedback/{token}", json={"rating": 1}).status_code == 409
    assert Review.query.filter(Review.service_record_id == FeedbackRequest.query.one().service_record_id).one().rating == 4
    # Looking at it again shows the answer.
    assert client.get(f"/api/feedback/{token}").get_json()["feedback"]["rating"] == 4


def test_ratings_are_checked(client, auth, data, outbox):
    token = sent_token(client, auth, data, outbox)
    for bad in ({}, {"rating": 0}, {"rating": 6}, {"rating": "five"}):
        assert client.post(f"/api/feedback/{token}", json=bad).status_code == 400
    assert client.post(f"/api/feedback/{token}", json={"rating": 3, "comment": "x" * 2001}).status_code == 400


def test_unknown_and_expired_links_are_refused(client, auth, data, outbox):
    assert client.get("/api/feedback/not-a-real-token").status_code == 404
    token = sent_token(client, auth, data, outbox)
    FeedbackRequest.query.one().expires_at = utcnow() - timedelta(minutes=1)
    db.session.commit()
    assert client.get(f"/api/feedback/{token}").status_code == 410
    assert client.post(f"/api/feedback/{token}", json={"rating": 5}).status_code == 410


def test_wrong_links_are_rate_limited(app, client):
    app.config.update(RATELIMIT_ENABLED=True, FEEDBACK_RATE_LIMIT="3 per hour")
    for _ in range(3):
        assert client.get("/api/feedback/guess").status_code == 404
    assert client.get("/api/feedback/guess").status_code == 429


def test_rating_in_the_app_answers_the_request(client, auth, data, outbox):
    token = sent_token(client, auth, data, outbox)
    record_id = FeedbackRequest.query.one().service_record_id
    response = client.post("/api/reviews", headers=auth("cust@acme.test"), json={"service_record_id": record_id, "rating": 2})
    assert response.status_code == 201, response.get_json()
    assert FeedbackRequest.query.one().answered_at is not None
    assert client.post(f"/api/feedback/{token}", json={"rating": 5}).status_code == 409
    # A rating of 2 is low: the managers hear about it.
    assert Notification.query.filter_by(title="Low rating").count() == 2


def test_feedback_settings(client, auth, data):
    url = "/api/company/settings"
    response = client.patch(url, headers=boss(auth), json={"feedback": {"enabled": False, "delay_days": 3, "review_link": "https://example.com/review"}})
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["settings"]["feedback"] == {"enabled": False, "delay_days": 3, "review_link": "https://example.com/review"}
    for bad in ({"delay_days": 15}, {"delay_days": -1}, {"enabled": "yes"}, {"review_link": "http://insecure.example"}, {"review_link": "javascript:alert(1)"}):
        assert client.patch(url, headers=boss(auth), json={"feedback": bad}).status_code == 400, bad
    assert client.patch(url, headers=boss(auth), json={"feedback": "on"}).status_code == 400
    # Clearing the link is fine.
    assert client.patch(url, headers=boss(auth), json={"feedback": {"review_link": ""}}).get_json()["settings"]["feedback"]["review_link"] is None


def test_managers_see_ratings_per_technician_and_the_average_is_real(client, auth, data, outbox):
    token = sent_token(client, auth, data, outbox)
    client.post(f"/api/feedback/{token}", json={"rating": 2})
    report = client.get("/api/reports", headers=boss(auth)).get_json()
    # One 2-star review: the average is 2.0, not five stars.
    assert report["rating"] == 2.0 and report["review_count"] == 1
    assert report["technician_ratings"] == [{"id": data["mechanic"], "name": "Mech One", "rating": 2.0, "reviews": 1}]
    assert "technician_ratings" not in client.get("/api/reports", headers=mech(auth)).get_json()
