"""Multiple branches: owners, branch managers, moving records, and branch scoping on every route."""
import pytest

from app import db
from app.models import Company, Customer, Job, Machine, Subscription, User
from app.models.branch import Branch
from conftest import make_user
from test_company_scoping import acme_records, attempts  # noqa: F401  (the fixture is used by name)


def boss(auth):
    return auth("boss@acme.test")


@pytest.fixture
def business(data):
    db.session.add(Subscription(company_id=data["acme"], plan="business", interval="month", status="active"))
    db.session.commit()


@pytest.fixture
def north(client, auth, data, business):
    """A second branch, North, with its own manager; everything else stays in the default branch."""
    response = client.post("/api/branches", headers=boss(auth), json={"name": "North", "address": "Kisumu"})
    assert response.status_code == 201, response.get_json()
    branch = Branch.query.filter_by(name="North").one()
    manager = make_user("North Boss", "north@acme.test", "boss", db.session.get(Company, data["acme"]))
    manager.branch_id = branch.id
    db.session.commit()
    return branch


def test_the_first_look_makes_a_default_branch_with_everything_in_it(client, auth, data, business):
    response = client.get("/api/branches", headers=boss(auth))
    assert response.status_code == 200, response.get_json()
    [main] = response.get_json()["branches"]
    assert main["name"] == "Main branch" and main["is_default"] is True
    assert main["technicians"] == 2 and main["customers"] == 1 and main["equipment"] == 1 and main["open_jobs"] == 1
    assert db.session.get(Job, data["job"]).branch_id == main["id"]


def test_two_requests_making_the_default_branch_at_once(client, auth, data, business, monkeypatch):
    """The other request made it between this one's look and its insert: this one uses that branch."""
    from app.services import branches

    made = branches.ensure_default_branch(data["acme"])
    db.session.commit()
    looks = []
    real_look = branches.default_branch

    def not_there_yet(company_id):
        looks.append(company_id)
        return None if len(looks) == 1 else real_look(company_id)

    monkeypatch.setattr(branches, "default_branch", not_there_yet)
    assert branches.ensure_default_branch(data["acme"]).id == made.id
    db.session.commit()
    assert Branch.query.filter_by(company_id=data["acme"]).count() == 1 and len(looks) == 2
    assert client.get("/api/branches", headers=boss(auth)).status_code == 200


def test_business_plan_only(client, auth, data):
    db.session.add(Subscription(company_id=data["acme"], plan="professional", interval="month", status="active"))
    db.session.commit()
    assert client.get("/api/branches", headers=boss(auth)).status_code == 403


def test_a_branch_manager_sees_only_their_branch(client, auth, data, north):
    manager = auth("north@acme.test")
    assert client.get("/api/jobs", headers=manager).get_json()["jobs"] == []
    assert client.get("/api/customers", headers=manager).get_json()["customers"] == []
    assert client.get("/api/machines", headers=manager).get_json()["machines"] == []
    assert client.get("/api/users/mechanics", headers=manager).get_json()["mechanics"] == []
    assert client.get(f"/api/jobs/{data['job']}", headers=manager).status_code == 404
    assert client.get("/api/reports", headers=manager).get_json()["jobs"]["total"] == 0
    # Move the customer: their equipment and unfinished jobs come along, and the manager sees them.
    assert client.post(f"/api/branches/{north.id}/assign", headers=boss(auth), json={"kind": "customer", "id": data["acme_customer"]}).status_code == 200
    assert [job["id"] for job in client.get("/api/jobs", headers=manager).get_json()["jobs"]] == [data["job"]]
    assert db.session.get(Machine, data["machine"]).branch_id == north.id
    # The owner still sees everything.
    assert len(client.get("/api/jobs", headers=boss(auth)).get_json()["jobs"]) == 1


def test_new_records_join_the_managers_branch(client, auth, data, north):
    manager = auth("north@acme.test")
    created = client.post("/api/jobs", headers=manager, json={"title": "North job", "description": "x"})
    assert created.status_code == 201, created.get_json()
    assert db.session.get(Job, created.get_json()["job"]["id"]).branch_id == north.id
    invited = client.post("/api/customers/invite", headers=manager, json={"name": "Lake Mills", "email": "lake@example.com", "role": "mechanic"})
    assert invited.status_code == 201, invited.get_json()
    from app.models import Invitation

    assert Invitation.query.filter_by(email="lake@example.com").one().branch_id == north.id


def test_branch_managers_cant_change_company_wide_settings(client, auth, data, north):
    manager = auth("north@acme.test")
    # Nor read the whole company's activity log, or other branches' customer accounts.
    assert client.get("/api/company/activity", headers=manager).status_code == 403
    assert [person["email"] for person in client.get("/api/users", headers=manager).get_json()["users"] if person["role"] == "customer"] == []
    for method, url, body in (
        ("POST", "/api/branches", {"name": "South"}),
        ("POST", "/api/checklists", {"job_type": "X", "items": [{"label": "a"}]}),
        ("PATCH", "/api/company/settings", {"currency": "USD"}),
        ("POST", "/api/billing/checkout", {"plan": "starter"}),
        ("POST", "/api/custom/fields", {"entity": "job", "label": "X"}),
    ):
        response = client.open(url, method=method, json=body, headers=manager)
        assert response.status_code == 403, (url, response.status_code)


def test_owner_switcher_narrows_to_one_branch(client, auth, data, north):
    headers = {**boss(auth), "X-Branch-Id": str(north.id)}
    assert client.get("/api/jobs", headers=headers).get_json()["jobs"] == []
    default = Branch.query.filter_by(is_default=True).one()
    assert len(client.get("/api/jobs", headers={**boss(auth), "X-Branch-Id": str(default.id)}).get_json()["jobs"]) == 1
    # Another company's branch ID is ignored.
    other = Branch(company_id=data["other"], name="Theirs")
    db.session.add(other)
    db.session.commit()
    assert len(client.get("/api/jobs", headers={**boss(auth), "X-Branch-Id": str(other.id)}).get_json()["jobs"]) == 1


def test_owners_manage_branches_and_managers(client, auth, data, north):
    main = Branch.query.filter_by(is_default=True).one()
    assert client.delete(f"/api/branches/{main.id}", headers=boss(auth)).status_code == 409
    # North has its manager: it isn't empty.
    assert client.delete(f"/api/branches/{north.id}", headers=boss(auth)).status_code == 409
    manager = User.query.filter_by(email="north@acme.test").one()
    assert client.post(f"/api/branches/{north.id}/assign", headers=boss(auth), json={"kind": "manager", "id": manager.id, "owner": True}).status_code == 200
    assert manager.branch_id is None
    assert client.delete(f"/api/branches/{north.id}", headers=boss(auth)).status_code == 200
    assert client.patch(f"/api/branches/{main.id}", headers=boss(auth), json={"name": "Nairobi"}).get_json()["branches"][0]["name"] == "Nairobi"


def test_the_last_owner_stays_an_owner(client, auth, data, north):
    boss2 = User.query.filter_by(email="boss2@acme.test").one()
    assert client.post(f"/api/branches/{north.id}/assign", headers=boss(auth), json={"kind": "manager", "id": boss2.id}).status_code == 200
    me = User.query.filter_by(email="boss@acme.test").one()
    assert client.post(f"/api/branches/{north.id}/assign", headers=boss(auth), json={"kind": "manager", "id": me.id}).status_code == 409


def test_branch_comparison(client, auth, data, north):
    client.post(f"/api/branches/{north.id}/assign", headers=boss(auth), json={"kind": "technician", "id": data["mechanic2"]})
    response = client.get("/api/branches/compare", headers=boss(auth))
    assert response.status_code == 200, response.get_json()
    rows = {row["name"]: row for row in response.get_json()["branches"]}
    assert rows["Main branch"]["technicians"] == 1 and rows["North"]["technicians"] == 1
    assert rows["Main branch"]["open_jobs"] == 1 and rows["North"]["open_jobs"] == 0
    assert client.get("/api/branches/compare", headers=auth("north@acme.test")).status_code == 403


def test_a_branch_manager_reaches_no_record_of_another_branch(client, auth, data, north, acme_records):
    """Every route with an ID, as North's manager, against the default branch's records."""
    manager = auth("north@acme.test")
    failures = []
    for method, url, body in attempts(acme_records):
        response = client.open(url, method=method, json=body, headers=manager)
        if response.status_code not in (403, 404):
            failures.append(f"{method} {url} -> {response.status_code}")
    assert failures == [], "\n".join(failures)
    assert db.session.get(User, data["mechanic"]).name == "Mech One"
    assert db.session.get(Customer, data["acme_customer"]).name == "Acme Customer"


def test_the_migration_puts_existing_records_into_a_default_branch(tmp_path):
    import sqlite3
    from pathlib import Path

    from flask_migrate import upgrade

    from app import create_app

    path = tmp_path / "existing.db"
    migrations = str(Path(__file__).resolve().parents[1] / "migrations")
    app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{path}"})
    with app.app_context():
        upgrade(directory=migrations, revision="0025_custom_fields")
    database = sqlite3.connect(path)
    database.executescript(
        """
        insert into company (id, name, language) values (1, 'Acme', 'en'), (2, 'Kampuni', 'sw');
        insert into customer (id, name, email, company_id) values (1, 'Cust', 'c@x.test', 1);
        insert into user (id, name, email, password_hash, role, company_id, token_version)
            values (1, 'Mech', 'm@x.test', 'x', 'mechanic', 1, 0), (2, 'Boss', 'b@x.test', 'x', 'boss', 1, 0);
        insert into machine (id, name, serial_no, customer_id, company_id, status) values (1, 'Gen', 'S1', 1, 1, 'Operational');
        insert into job (id, title, description, priority, status, company_id, created_at) values (1, 'Fix', 'Broken', 'Medium', 'Pending', 1, '2026-01-01');
        """
    )
    database.commit()
    database.close()
    with app.app_context():
        upgrade(directory=migrations)
    database = sqlite3.connect(path)
    branches = database.execute("select id, company_id, name, is_default from branch order by company_id").fetchall()
    assert [(row[1], row[2], row[3]) for row in branches] == [(1, "Main branch", 1), (2, "Tawi kuu", 1)]
    main = branches[0][0]
    for table in ("job", "machine", "customer"):
        assert database.execute(f"select branch_id from {table}").fetchone() == (main,)
    # Technicians join it; managers stay owners.
    assert database.execute("select role, branch_id from user order by id").fetchall() == [("mechanic", main), ("boss", None)]


def test_the_scope_listeners_are_added_once(app):
    """Every app made (the tests make one each) shares one pair of listeners."""
    from sqlalchemy import event
    from sqlalchemy.orm import Session

    from app import create_app
    from app.services import branches

    before = branches._listeners
    create_app({"SQLALCHEMY_DATABASE_URI": "sqlite://", "TESTING": True})
    create_app({"SQLALCHEMY_DATABASE_URI": "sqlite://", "TESTING": True})
    assert branches._listeners == before and len(before) == 2
    assert event.contains(Session, "do_orm_execute", before[0]) and event.contains(Session, "before_flush", before[1])
