"""Each person downloads their own data, and technicians and customers can ask to be deleted."""
from app import db
from app.models.location import Shift
from app.models.notification import Notification
from app.models.security import AuditEvent
from app.models.user import User


def test_a_person_downloads_only_their_own_data(client, auth, data):
    answer = client.get("/api/users/me/export", headers=auth("mech@acme.test"))
    assert answer.status_code == 200 and "attachment" in answer.headers["Content-Disposition"]
    body = answer.get_json()
    mech = User.query.filter_by(email="mech@acme.test").one()
    assert body["account"]["email"] == "mech@acme.test" and "password_hash" not in answer.get_data(as_text=True)
    assert all(row["user_id"] == mech.id for row in body["shifts"]) and len(body["shifts"]) == Shift.query.filter_by(user_id=mech.id).count()
    assert AuditEvent.query.filter_by(action="own_data_exported", user_id=mech.id).count() == 1
    for email in ("boss@acme.test", "cust@acme.test"):
        assert client.get("/api/users/me/export", headers=auth(email)).get_json()["account"]["email"] == email


def test_technicians_and_customers_ask_to_be_deleted_and_managers_are_told(client, auth, data):
    assert client.post("/api/users/me/deletion-request", headers=auth("boss@acme.test")).status_code == 403
    assert client.post("/api/users/me/deletion-request", headers=auth("cust@acme.test")).status_code == 200
    bosses = User.query.filter_by(company_id=data["acme"], role="boss").all()
    for boss in bosses:
        assert Notification.query.filter_by(user_id=boss.id, title="Account deletion asked").count() == 1
    other_bosses = User.query.filter(User.company_id != data["acme"], User.role == "boss").all()
    assert not Notification.query.filter(Notification.user_id.in_([b.id for b in other_bosses]), Notification.title == "Account deletion asked").count()
    assert AuditEvent.query.filter_by(action="deletion_asked").one().company_id == data["acme"]
