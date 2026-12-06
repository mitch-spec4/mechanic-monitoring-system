import pytest

from app import db
from app.models.billing import Subscription
from app.models.integrations import ApiKey
from app.models.job import Job
from app.models.machine import Machine
from app.models.security import AuditEvent
from app.models.user import User
from tests.conftest import PASSWORD, login


@pytest.fixture
def owner(data):
    """Acme's first manager is also one of the platform's owners."""
    user = db.session.get(User, data["boss"])
    user.is_platform_admin = True
    db.session.commit()
    return user


def test_only_flagged_managers_reach_the_platform_pages(client, auth, data, owner):
    for email in ("boss2@acme.test", "mech@acme.test", "cust@acme.test", "boss@other.test"):
        for method, url in (("get", "/api/platform/overview"), ("get", "/api/platform/companies"), ("post", f"/api/platform/companies/{data['other']}/suspend"), ("post", f"/api/platform/companies/{data['other']}/reactivate")):
            assert getattr(client, method)(url, headers=auth(email)).status_code == 403, (email, url)
    assert client.get("/api/platform/overview").status_code == 401
    assert client.get("/api/platform/overview", headers=auth("boss@acme.test")).status_code == 200


def test_the_overview_counts_companies_people_and_plan_income(client, auth, data, owner):
    db.session.add(Subscription(company_id=data["other"], plan="starter", interval="month", status="active"))
    db.session.commit()
    overview = client.get("/api/platform/overview", headers=auth("boss@acme.test")).get_json()["overview"]
    assert overview["companies"]["total"] == 2 and overview["companies"]["suspended"] == 0
    assert overview["users"] == {"boss": 3, "mechanic": 3, "customer": 1}
    assert overview["money"]["monthly_recurring_cents"] == 150_000 and overview["currency"] == "KES"
    assert "application_errors" in overview["not_tracked_here"]
    rows = {row["name"]: row for row in client.get("/api/platform/companies", headers=auth("boss@acme.test")).get_json()["companies"]}
    assert set(rows) == {"Acme Service", "Other Co"} and rows["Other Co"]["plan"] == "starter" and rows["Other Co"]["users"] == 2
    found = client.get("/api/platform/companies?q=other", headers=auth("boss@acme.test")).get_json()
    assert [row["name"] for row in found["companies"]] == ["Other Co"] and found["total"] == 1


def test_a_suspended_company_is_locked_out_but_loses_nothing(client, auth, data, owner):
    admin, theirs = auth("boss@acme.test"), auth("boss@other.test")
    key = ApiKey(company_id=data["other"], name="ERP", prefix="abcd1234", key_hash="1" * 64, scopes=["jobs:read"])
    db.session.add(key)
    db.session.commit()
    assert client.post(f"/api/platform/companies/{data['other']}/suspend", json={}, headers=admin).status_code == 400  # a reason is needed
    done = client.post(f"/api/platform/companies/{data['other']}/suspend", json={"reason": "Unpaid for 90 days"}, headers=admin)
    assert done.status_code == 200 and done.get_json()["company"]["suspended"] is True
    assert client.post(f"/api/platform/companies/{data['other']}/suspend", json={"reason": "again"}, headers=admin).status_code == 409
    # Existing sessions and new sign-ins are refused, with a message the app can show.
    refused = client.get("/api/jobs", headers=theirs)
    assert refused.status_code == 403 and refused.get_json()["suspended"] is True
    signed_in = login(client, "boss@other.test")
    assert signed_in.status_code == 403 and signed_in.get_json()["suspended"] is True
    # Another company is untouched, and nothing was deleted.
    assert client.get("/api/jobs", headers=auth("boss2@acme.test")).status_code == 200
    assert Machine.query.filter_by(company_id=data["other"]).count() == 1 and User.query.filter_by(company_id=data["other"]).count() == 2
    assert Job.query.filter_by(company_id=data["acme"]).count() == 1
    assert [e.detail for e in AuditEvent.query.filter_by(company_id=data["other"], action="company_suspended")] == ["Unpaid for 90 days"]
    # Back again.
    assert client.post(f"/api/platform/companies/{data['other']}/reactivate", headers=admin).status_code == 200
    assert client.get("/api/jobs", headers=theirs).status_code == 200
    assert login(client, "boss@other.test").status_code == 200
    assert AuditEvent.query.filter_by(company_id=data["other"], action="company_reactivated").count() == 1
    assert client.post(f"/api/platform/companies/{data['other']}/reactivate", headers=admin).status_code == 409


def test_owners_cannot_suspend_their_own_company_or_a_missing_one(client, auth, data, owner):
    admin = auth("boss@acme.test")
    assert client.post(f"/api/platform/companies/{data['acme']}/suspend", json={"reason": "x"}, headers=admin).status_code == 409
    assert client.post("/api/platform/companies/99999/suspend", json={"reason": "x"}, headers=admin).status_code == 404


def test_a_suspended_company_loses_its_api_keys_too(client, auth, data, owner):
    from app.services.integrations import new_api_key

    key, prefix, digest = new_api_key()
    db.session.add(ApiKey(company_id=data["other"], name="ERP", prefix=prefix, key_hash=digest, scopes=["jobs:read"]))
    db.session.commit()
    bearer = {"Authorization": f"Bearer {key}"}
    first = client.get("/api/v1/jobs", headers=bearer)
    assert first.status_code in (200, 403) and "suspended" not in (first.get_json() or {}).get("error", "")
    client.post(f"/api/platform/companies/{data['other']}/suspend", json={"reason": "x"}, headers=auth("boss@acme.test"))
    assert "suspended" in client.get("/api/v1/jobs", headers=bearer).get_json()["error"]


def test_the_server_command_is_the_only_way_to_become_an_owner(app, client, auth, data):
    runner = app.test_cli_runner()
    assert "No manager account" in runner.invoke(args=["make-platform-admin", "mech@acme.test"]).output
    assert db.session.get(User, data["mechanic"]).is_platform_admin is False
    assert runner.invoke(args=["make-platform-admin", "boss2@acme.test"]).exit_code == 0
    db.session.expire_all()
    assert db.session.get(User, data["boss2"]).is_platform_admin is True
    # Nothing in the API can set it, whatever a manager sends.
    for url, body in (("/api/users/me", {"is_platform_admin": True}), (f"/api/users/{data['boss']}", {"is_platform_admin": True})):
        client.patch(url, json=body, headers=auth("boss@acme.test"))
    db.session.expire_all()
    assert db.session.get(User, data["boss"]).is_platform_admin is False
    assert runner.invoke(args=["make-platform-admin", "boss2@acme.test", "--remove"]).exit_code == 0
    db.session.expire_all()
    assert db.session.get(User, data["boss2"]).is_platform_admin is False


def test_the_user_payload_says_whether_someone_is_an_owner(client, data, owner):
    assert login(client, "boss@acme.test").get_json()["user"]["is_platform_admin"] is True
    assert login(client, "boss2@acme.test").get_json()["user"]["is_platform_admin"] is False


def test_owners_can_change_a_plan_or_give_trial_days(client, auth, data, owner):
    from app.models.billing import Subscription

    admin = auth("boss@acme.test")
    url = f"/api/platform/companies/{data['other']}/plan"
    assert client.post(url, json={}, headers=admin).status_code == 400
    assert client.post(url, json={"plan": "nonsense"}, headers=admin).status_code == 400
    assert client.post(url, json={"plan": "professional", "extra_mechanics": 2}, headers=admin).get_json()["company"]["plan"] == "professional"
    row = Subscription.query.filter_by(company_id=data["other"]).one()
    assert (row.plan, row.extra_mechanics) == ("professional", 2)
    # Trial days: from today; a company with a paid plan keeps it.
    done = client.post(url, json={"trial_days": 10}, headers=admin)
    assert done.status_code == 200 and done.get_json()["company"]["plan_state"] == "trialing"
    row.status, row.current_period_end = "active", None
    db.session.commit()
    assert client.post(url, json={"trial_days": 10}, headers=admin).status_code == 409
    # A plan too small for the team is refused (Other Co has one technician, so Starter fits; 0 extra is fine).
    assert client.post(url, json={"plan": "starter", "extra_mechanics": 0}, headers=admin).status_code == 200
    assert AuditEvent.query.filter_by(company_id=data["other"], action="plan_changed").count() >= 3
    for who in ("boss@other.test", "mech@acme.test"):
        assert client.post(url, json={"plan": "starter"}, headers=auth(who)).status_code == 403
