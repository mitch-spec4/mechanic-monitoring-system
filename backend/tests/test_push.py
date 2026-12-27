"""Job alerts on a technician's phone: who can turn them on, what is sent, and when nothing is."""
import base64
import io
import json
import urllib.error

import http_ece
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app import db
from app.models import Notification, PushSubscription, User
from app.services import push
from app.services.accounts import forget_sign_in
from app.services.notifications import notify

FCM = "https://fcm.googleapis.com/fcm/send/phone-1"


class Phone:
    """What a browser does: gives an address and keys, and decrypts what arrives."""

    def __init__(self, endpoint=FCM):
        self.key, self.auth, self.endpoint = ec.generate_private_key(ec.SECP256R1()), b"0123456789abcdef", endpoint

    def json(self):
        point = self.key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
        return {"endpoint": self.endpoint, "keys": {"p256dh": push._encode(point), "auth": push._encode(self.auth)}}

    def read(self, sent):
        return json.loads(http_ece.decrypt(sent.data, private_key=self.key, auth_secret=self.auth, version="aes128gcm"))


@pytest.fixture
def sent(monkeypatch):
    """Requests to push services, answered with `answer` (201 unless a test changes it)."""

    class Sent(list):
        answer = 201

    box = Sent()

    def urlopen(outgoing, timeout):
        box.append(outgoing)
        if box.answer != 201:
            raise urllib.error.HTTPError(outgoing.full_url, box.answer, "no", {}, io.BytesIO())
        reply = io.BytesIO()
        reply.status = 201
        return reply

    monkeypatch.setattr(push.urllib.request, "urlopen", urlopen)
    return box


def turn_on(client, headers, phone):
    return client.post("/api/notifications/push", json=phone.json(), headers=headers)


def new_job(client, auth, data, technician="mech@acme.test"):
    mechanic = User.query.filter_by(email=technician).one()
    body = {"title": "Pump leaks", "description": "Oil on the floor", "customer_id": data["acme_customer"], "machine_id": data["machine"], "mechanic_id": mechanic.id}
    answer = client.post("/api/jobs", json=body, headers=auth("boss@acme.test"))
    assert answer.status_code == 201, answer.get_json()
    answer.close()
    return answer


def test_a_new_job_reaches_the_technicians_phone_encrypted_and_signed(app, client, auth, data, sent):
    phone, other = Phone(), Phone("https://web.push.apple.com/other")
    assert turn_on(client, auth("mech@acme.test"), phone).status_code == 200
    assert turn_on(client, auth("mech2@acme.test"), other).status_code == 200
    new_job(client, auth, data)
    [request] = sent  # not the other technician's phone
    assert request.full_url == FCM and b"Pump" not in request.data
    assert phone.read(request) == {"title": "New job assigned", "body": "Pump leaks was assigned to you."}
    token, key = request.get_header("Authorization").removeprefix("vapid t=").split(", k=")
    assert key == client.get("/api/notifications/push", headers=auth("mech@acme.test")).get_json()["key"]
    signer = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), push._decode(key))
    assert jwt.decode(token, signer, algorithms=["ES256"], audience="https://fcm.googleapis.com")["sub"].startswith("http")


@pytest.mark.parametrize("kind, saved, alerts", [("job", True, 1), ("job", False, 0), ("review", True, 0)])
def test_alerts_are_for_job_news_that_was_saved(app, client, auth, data, sent, kind, saved, alerts):
    turn_on(client, auth("mech@acme.test"), Phone())
    mechanic = User.query.filter_by(email="mech@acme.test").one().id
    with app.test_request_context():
        notify(mechanic, "News", "Something happened", kind)
        db.session.flush()
        db.session.commit() if saved else db.session.rollback()
        app.process_response(app.response_class()).close()
    assert len(sent) == alerts


def test_a_phone_that_turned_alerts_off_is_forgotten_and_a_failing_service_is_not(client, auth, data, sent):
    turn_on(client, auth("mech@acme.test"), Phone())
    sent.answer = 503
    new_job(client, auth, data)
    db.session.expire_all()
    assert PushSubscription.query.count() == 1 and Notification.query.filter_by(title="New job assigned").count() == 1
    sent.answer = 410
    new_job(client, auth, data)
    db.session.expire_all()
    assert len(sent) == 2 and PushSubscription.query.count() == 0


def test_alerts_stop_at_a_password_change_and_when_the_person_is_removed(app, client, auth, data, sent):
    phone, mechanic = Phone(), User.query.filter_by(email="mech@acme.test").one()
    turn_on(client, auth("mech@acme.test"), phone)
    mechanic.token_version += 1
    db.session.commit()
    new_job(client, auth, data)
    assert sent == []
    assert turn_on(client, auth("mech@acme.test"), phone).status_code == 200  # the app says so again when it opens
    new_job(client, auth, data)
    assert len(sent) == 1
    forget_sign_in(mechanic)
    assert PushSubscription.query.count() == 0


def test_a_shared_phone_alerts_whoever_uses_it_now_and_five_phones_is_the_most(client, auth, data):
    phone = Phone()
    for email in ("mech@acme.test", "mech2@acme.test"):
        assert turn_on(client, auth(email), phone).status_code == 200
    assert PushSubscription.query.one().user_id == User.query.filter_by(email="mech2@acme.test").one().id
    for number in range(7):
        turn_on(client, auth("mech@acme.test"), Phone(f"{FCM}{number}"))
    db.session.expire_all()
    kept = PushSubscription.query.filter_by(user_id=User.query.filter_by(email="mech@acme.test").one().id).all()
    assert sorted(one.endpoint[-1] for one in kept) == list("23456")


def test_only_technicians_and_only_real_push_services(client, auth, data):
    for email in ("boss@acme.test", "cust@acme.test"):
        assert turn_on(client, auth(email), Phone()).status_code == 403
    assert client.post("/api/notifications/push", json=Phone().json()).status_code == 401
    mech = auth("mech@acme.test")
    for address in ("http://fcm.googleapis.com/x", "https://127.0.0.1/x", "https://evilfcm.googleapis.com.example/x", "https://notfcm.googleapis.com/x",
                    "https://fcm.googleapis.com:8080/x", "https://fcm.googleapis.com@10.0.0.1/x", "", None, 5):
        assert turn_on(client, mech, Phone(address)).status_code == 400, address
    bad_key = {"endpoint": FCM, "keys": {"p256dh": base64.urlsafe_b64encode(b"\x04" + b"1" * 64).decode(), "auth": push._encode(b"0" * 16)}}
    for body in (bad_key, {**Phone().json(), "keys": {}}, {}, [], None):
        assert client.post("/api/notifications/push", json=body, headers=mech).status_code == 400
    assert PushSubscription.query.count() == 0
