"""Workflow automations: rules, conditions, actions, the log, and the safety limits."""
from datetime import timedelta

import pytest

from app import db
from app.models import Company, Job, Machine, Notification, Subscription
from app.models.automation import AutomationRule, AutomationRun
from app.services import automations
from app.services.equipment import company_today
from conftest import SIGNED


def boss(auth):
    return auth("boss@acme.test")


def mech(auth):
    return auth("mech@acme.test")


@pytest.fixture
def business(data):
    db.session.add(Subscription(company_id=data["acme"], plan="business", interval="month", status="active"))
    db.session.commit()


@pytest.fixture
def outbox(app):
    box = app.extensions["email"].outbox
    box.clear()
    return box


def add_rule(client, auth, **rule):
    response = client.post("/api/automations", headers=boss(auth), json={"name": "Rule", "enabled": True, **rule})
    assert response.status_code == 201, response.get_json()
    return response.get_json()["rules"][-1]


def test_ready_made_rules_start_switched_off(client, auth, data, business):
    response = client.get("/api/automations", headers=boss(auth))
    assert response.status_code == 200, response.get_json()
    body = response.get_json()
    assert [rule["preset"] for rule in body["rules"]] == ["report_on_completion", "chase_overdue", "remind_before_visits"]
    assert not any(rule["enabled"] for rule in body["rules"])
    assert {item["key"] for item in body["options"]["triggers"]} >= {"job_created", "job_overdue", "low_rating", "service_due", "request_received"}
    # Only once.
    client.get("/api/automations", headers=boss(auth))
    assert AutomationRule.query.count() == 3


def test_business_plan_only_and_managers_only(client, auth, data):
    db.session.add(Subscription(company_id=data["acme"], plan="professional", interval="month", status="active"))
    db.session.commit()
    assert client.get("/api/automations", headers=boss(auth)).status_code == 403
    assert client.get("/api/automations", headers=mech(auth)).status_code == 403


def test_rules_are_checked(client, auth, data, business):
    url = "/api/automations"
    bad = [
        {"name": "x", "trigger": "rain", "action": "notify_role", "params": {"message": "hi"}},
        {"name": "x", "trigger": "job_created", "action": "launch", "params": {}},
        {"name": "x", "trigger": "job_created", "action": "notify_role", "params": {}},
        {"name": "x", "trigger": "job_created", "action": "change_status", "params": {"status": "Completed"}},
        {"name": "x", "trigger": "job_created", "action": "assign_technician", "params": {"mechanic_id": data["other_mechanic"]}},
        {"name": "x", "trigger": "request_received", "action": "assign_technician", "params": {"mechanic_id": data["mechanic"]}},
        {"name": "x", "trigger": "job_created", "action": "notify_role", "params": {"message": "hi"}, "conditions": {"colour": "red"}},
        {"name": "x", "trigger": "job_created", "action": "notify_role", "params": {"message": "hi"}, "conditions": {"customer_id": data["other_customer"]}},
    ]
    for rule in bad:
        assert client.post(url, headers=boss(auth), json=rule).status_code in (400, 404), rule
    assert client.post(url, headers=mech(auth), json={}).status_code == 403


def test_a_new_job_notifies_managers(client, auth, data, business):
    add_rule(client, auth, trigger="job_created", action="notify_role", params={"to": "managers", "message": "New: {job} for {customer}"})
    client.post("/api/jobs", headers=boss(auth), json={"title": "Check pump", "description": "x", "customer_id": data["acme_customer"]})
    notes = Notification.query.filter_by(type="automation").all()
    assert {note.user_id for note in notes} == {data["boss"], data["boss2"]}
    assert notes[0].message == "Rule: New: Check pump for Acme Customer"
    assert AutomationRun.query.one().outcome == "done"


def test_conditions_must_all_match(client, auth, data, business):
    add_rule(client, auth, trigger="job_created", action="notify_role", params={"message": "Urgent!"}, conditions={"priority": "Urgent", "job_type": "Repair"})
    client.post("/api/jobs", headers=boss(auth), json={"title": "A", "description": "x", "priority": "Urgent", "job_type": "Inspection"})
    assert Notification.query.filter_by(type="automation").count() == 0
    client.post("/api/jobs", headers=boss(auth), json={"title": "B", "description": "x", "priority": "Urgent", "job_type": "repair"})
    assert Notification.query.filter_by(type="automation").count() == 2


def test_completion_emails_the_customer_with_the_ready_made_rule(client, auth, data, business, outbox):
    client.get("/api/automations", headers=boss(auth))
    preset = AutomationRule.query.filter_by(preset="report_on_completion").one()
    client.patch(f"/api/automations/{preset.id}", headers=boss(auth), json={"enabled": True})
    client.patch(f"/api/jobs/{data['job']}", headers=mech(auth), json={"status": "In Progress"})
    entry = client.get(f"/api/jobs/{data['job']}", headers=mech(auth)).get_json()["job"]["entries"][0]
    client.patch(f"/api/jobs/{data['job']}/entries/{entry['id']}", headers=mech(auth), json={"work_done": "Done"})
    outbox.clear()
    assert client.patch(f"/api/jobs/{data['job']}", headers=mech(auth), json={"status": "Completed", **SIGNED}).status_code == 200
    sent = [message for message in outbox if message["Subject"] == "Send the report on completion"]
    assert [message["To"] for message in sent] == ["cust@acme.test"]
    assert "Acme Service has completed Fix generator" in sent[0].get_body(preferencelist=("plain",)).get_content()


def test_assigning_from_a_rule_does_not_fire_more_rules(client, auth, data, business):
    """No loops: the assignment a rule makes doesn't fire 'job assigned'."""
    add_rule(client, auth, name="Auto-assign", trigger="job_created", action="assign_technician", params={"mechanic_id": data["mechanic2"]})
    add_rule(client, auth, name="On assign", trigger="job_assigned", action="notify_role", params={"to": "technician", "message": "Yours"})
    created = client.post("/api/jobs", headers=boss(auth), json={"title": "Auto", "description": "x"}).get_json()["job"]
    job = db.session.get(Job, created["id"])
    assert job.mechanic_id == data["mechanic2"] and job.status == "Assigned"
    assert Notification.query.filter_by(type="automation").count() == 0
    # Assigned by a person, it fires.
    client.patch(f"/api/jobs/{job.id}", headers=boss(auth), json={"mechanic_id": data["mechanic"]})
    assert Notification.query.filter_by(type="automation", user_id=data["mechanic"]).count() == 1


def test_a_failed_action_is_logged_and_changes_nothing(client, auth, data, business):
    add_rule(client, auth, trigger="job_created", action="change_status", params={"status": "Paused"})
    created = client.post("/api/jobs", headers=boss(auth), json={"title": "Can't pause", "description": "x"})
    assert created.status_code == 201
    run = AutomationRun.query.one()
    assert run.outcome == "failed" and "Pending job can't move to Paused" in run.detail
    log = client.get("/api/automations", headers=boss(auth)).get_json()["log"]
    assert log[0]["outcome"] == "failed" and log[0]["rule"] == "Rule"


def test_overdue_runs_once_per_job(client, auth, data, business):
    add_rule(client, auth, trigger="job_overdue", action="notify_role", params={"message": "{job} is late"})
    job = db.session.get(Job, data["job"])
    job.due_date = company_today(db.session.get(Company, job.company_id)) - timedelta(days=3)
    db.session.commit()
    assert automations.daily()["overdue"] == 1
    assert automations.daily()["overdue"] == 0
    assert Notification.query.filter_by(type="automation").count() == 2


def test_tomorrows_jobs(client, auth, data, business, outbox):
    add_rule(client, auth, trigger="visit_tomorrow", action="email_staff", params={"to": "technician", "message": "Tomorrow: {job} ({equipment})"})
    job = db.session.get(Job, data["job"])
    job.due_date = company_today(db.session.get(Company, job.company_id)) + timedelta(days=1)
    db.session.commit()
    assert automations.daily()["tomorrow"] == 1
    assert outbox[-1]["To"] == "mech@acme.test"
    assert "Tomorrow: Fix generator (Generator)" in outbox[-1].get_body(preferencelist=("plain",)).get_content()


def test_requests_fire_with_equipment_conditions(client, auth, data, business):
    db.session.get(Machine, data["machine"]).equipment_type = "Generator"
    db.session.commit()
    add_rule(client, auth, trigger="request_received", action="notify_role", params={"message": "Generator request: {job}"}, conditions={"equipment_type": "generator"})
    response = client.post("/api/customers/requests", headers=auth("cust@acme.test"), json={"machine_id": data["machine"], "subject": "Smoke", "description": "Black smoke"})
    assert response.status_code == 201
    assert Notification.query.filter_by(type="automation").first().message == "Rule: Generator request: Smoke"


def test_the_hourly_limit_holds_runs_back(client, auth, data, business, app):
    app.config["AUTOMATION_HOURLY_LIMIT"] = 2
    add_rule(client, auth, trigger="job_created", action="notify_role", params={"message": "hi"})
    for number in range(3):
        client.post("/api/jobs", headers=boss(auth), json={"title": f"Job {number}", "description": "x"})
    assert [run.outcome for run in AutomationRun.query.order_by(AutomationRun.id).all()] == ["done", "done", "skipped"]


def test_placeholders_are_only_replaced_not_run(client, auth, data, business):
    add_rule(client, auth, trigger="job_created", action="notify_role", params={"message": "{job.__class__} {0} {job}"})
    client.post("/api/jobs", headers=boss(auth), json={"title": "Safe", "description": "x"})
    assert Notification.query.filter_by(type="automation").first().message == "Rule: {job.__class__} {0} Safe"


def test_rules_are_company_scoped(client, auth, data, business):
    rule = add_rule(client, auth, trigger="job_created", action="notify_role", params={"message": "hi"})
    assert client.patch(f"/api/automations/{rule['id']}", headers=auth("boss@other.test"), json={"enabled": False}).status_code in (403, 404)
    # Another company's jobs don't fire it.
    other = Job(title="Theirs", description="x", company_id=data["other"], status="Pending")
    db.session.add(other)
    db.session.commit()
    automations.fire("job_created", data["other"], job=other)
    assert AutomationRun.query.count() == 0


def test_deleting_a_rule_keeps_its_log(client, auth, data, business):
    rule = add_rule(client, auth, trigger="job_created", action="notify_role", params={"message": "hi"})
    client.post("/api/jobs", headers=boss(auth), json={"title": "One", "description": "x"})
    assert client.delete(f"/api/automations/{rule['id']}", headers=boss(auth)).status_code == 200
    assert AutomationRun.query.one().rule_id is None


def test_ready_made_rules_are_in_the_companys_language(client, auth, data, business):
    db.session.get(Company, data["acme"]).language = "sw"
    db.session.commit()
    rules = client.get("/api/automations", headers=boss(auth)).get_json()["rules"]
    assert rules[0]["name"] == "Tuma ripoti kazi ikikamilika"


def test_ready_made_rules_are_added_once_even_if_asked_twice_at_once(client, auth, data, business):
    """Two page loads at the same moment: the second insert hits the unique (company, preset)."""
    from app.services.automations import add_presets, ensure_presets

    ensure_presets(data["acme"])
    db.session.commit()
    with pytest.raises(Exception):
        with db.session.begin_nested():
            add_presets(data["acme"])
    db.session.rollback()
    ensure_presets(data["acme"])
    assert AutomationRule.query.filter(AutomationRule.preset.isnot(None)).count() == 3
