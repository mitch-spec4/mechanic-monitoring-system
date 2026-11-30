"""Meters on equipment, readings, and maintenance by reading, by date or whichever comes first."""
from datetime import date, timedelta

import pytest

from app import db
from app.models import Job, MaintenancePlan, Notification, Subscription
from app.models.equipment import MeterReading
from app.services import equipment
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


def add_meter(client, auth, data, name="Engine hours", unit="hours"):
    response = client.post(f"/api/machines/{data['machine']}/meters", headers=boss(auth), json={"name": name, "unit": unit})
    assert response.status_code == 201, response.get_json()
    return next(meter for meter in response.get_json()["machine"]["meters"] if meter["name"] == name)


def read(client, headers, meter_id, value, **extra):
    return client.post(f"/api/meters/{meter_id}/readings", headers=headers, json={"value": value, **extra})


def test_a_manager_adds_meters_and_staff_record_readings(client, auth, data):
    meter = add_meter(client, auth, data)
    assert meter["unit"] == "hours" and meter["current"] is None
    assert read(client, boss(auth), meter["id"], "120").status_code == 201
    response = read(client, mech(auth), meter["id"], 130.5, note="Before service")
    assert response.status_code == 201, response.get_json()
    out = response.get_json()["meter"]
    assert out["current"] == "130.5"
    assert [r["value"] for r in out["readings"]] == ["130.5", "120"]
    assert out["readings"][0]["recorded_by"] == "Mech One" and out["readings"][0]["note"] == "Before service"
    # The equipment page shows them, to customers as well (read only).
    page = client.get(f"/api/machines/{data['machine']}", headers=auth("cust@acme.test")).get_json()["machine"]
    assert page["meters"][0]["current"] == "130.5" and page["can_record_readings"] is False


def test_meters_are_checked(client, auth, data):
    url = f"/api/machines/{data['machine']}/meters"
    assert client.post(url, headers=boss(auth), json={"name": "Odometer", "unit": "furlongs"}).status_code == 400
    assert client.post(url, headers=boss(auth), json={"unit": "km"}).status_code == 400
    assert client.post(url, headers=mech(auth), json={"name": "Odometer", "unit": "km"}).status_code == 403
    add_meter(client, auth, data, "Odometer", "km")
    assert client.post(url, headers=boss(auth), json={"name": "odometer", "unit": "km"}).status_code == 409
    assert client.post(f"/api/machines/{data['other_machine']}/meters", headers=boss(auth), json={"name": "X", "unit": "km"}).status_code == 404


def test_readings_never_go_down_unless_reset(client, auth, data):
    meter = add_meter(client, auth, data)
    read(client, boss(auth), meter["id"], 500)
    lower = read(client, mech(auth), meter["id"], 450)
    assert lower.status_code == 409
    assert "lower than the last one (500" in lower.get_json()["error"]
    assert read(client, mech(auth), meter["id"], 3, reset=True, note="New hour meter fitted").status_code == 201
    assert read(client, mech(auth), meter["id"], 10).status_code == 201
    for bad in ({"value": -1}, {"value": "lots"}, {"value": True}, {}, {"value": 1, "reset": "yes"}):
        assert client.post(f"/api/meters/{meter['id']}/readings", headers=boss(auth), json=bad).status_code == 400, bad


def test_a_late_reading_cant_be_higher_than_a_later_one(client, auth, data):
    meter = add_meter(client, auth, data)
    read(client, boss(auth), meter["id"], 500)
    earlier = (utcnow() - timedelta(days=2)).isoformat()
    response = read(client, mech(auth), meter["id"], 600, reading_at=earlier)
    assert response.status_code == 409
    assert read(client, mech(auth), meter["id"], 400, reading_at=earlier).status_code == 201


def test_reading_access(client, auth, data):
    meter = add_meter(client, auth, data)
    assert read(client, auth("cust@acme.test"), meter["id"], 1).status_code == 403
    assert read(client, auth("mech2@acme.test"), meter["id"], 1).status_code == 404
    assert read(client, auth("boss@other.test"), meter["id"], 1).status_code == 404
    # A job given with a reading has to be on this equipment and the technician's.
    other_job = Job(title="Elsewhere", description="x", company_id=data["acme"], status="Pending")
    db.session.add(other_job)
    db.session.commit()
    assert read(client, mech(auth), meter["id"], 1, job_id=other_job.id).status_code == 404
    assert read(client, mech(auth), meter["id"], 1, job_id=data["job"]).status_code == 201


def test_a_switched_off_meter_takes_no_readings_and_only_unused_ones_are_deleted(client, auth, data):
    meter = add_meter(client, auth, data)
    read(client, boss(auth), meter["id"], 1)
    assert client.delete(f"/api/meters/{meter['id']}", headers=boss(auth)).status_code == 409
    assert client.patch(f"/api/meters/{meter['id']}", headers=boss(auth), json={"active": False}).status_code == 200
    assert read(client, boss(auth), meter["id"], 2).status_code == 409
    spare = add_meter(client, auth, data, "Cycles", "cycles")
    assert client.delete(f"/api/meters/{spare['id']}", headers=boss(auth)).status_code == 200


def test_meters_need_planned_maintenance_in_the_plan(client, auth, data):
    meter = add_meter(client, auth, data)
    db.session.add(Subscription(company_id=data["acme"], plan="starter", interval="month", status="active"))
    db.session.commit()
    assert read(client, boss(auth), meter["id"], 1).status_code == 403
    assert client.post(f"/api/machines/{data['machine']}/meters", headers=boss(auth), json={"name": "Km", "unit": "km"}).status_code == 403
    assert client.get(f"/api/jobs/{data['job']}", headers=mech(auth)).get_json()["job"]["meters"] == []


def test_the_worksheet_lists_the_equipments_meters(client, auth, data):
    meter = add_meter(client, auth, data)
    read(client, boss(auth), meter["id"], 42)
    sheet = client.get(f"/api/jobs/{data['job']}", headers=mech(auth)).get_json()["job"]
    assert sheet["meters"] == [{"id": meter["id"], "name": "Engine hours", "unit": "hours", "current": "42", "current_at": sheet["meters"][0]["current_at"]}]
    assert "meters" not in client.get(f"/api/jobs/{data['job']}", headers=auth("cust@acme.test")).get_json()["job"]


def plan_by_reading(client, auth, data, meter_id, every="250", **extra):
    response = client.post(
        f"/api/machines/{data['machine']}/plans",
        headers=boss(auth),
        json={"title": "250-hour service", "trigger": "reading", "meter_id": meter_id, "every_reading": every, **extra},
    )
    assert response.status_code == 201, response.get_json()
    return response.get_json()["machine"]["plans"][0]


def test_a_plan_by_reading_comes_due_when_a_reading_reaches_it(client, auth, data, outbox):
    meter = add_meter(client, auth, data)
    read(client, boss(auth), meter["id"], 100)
    plan = plan_by_reading(client, auth, data, meter["id"])
    assert plan["next_reading"] == "350" and plan["next_due"] is None and plan["state"] == "scheduled"
    # Within 10% of the interval (25 hours): due, its job is made and everyone is told, once.
    read(client, mech(auth), meter["id"], 330)
    job = Job.query.filter_by(plan_id=plan["id"]).one()
    assert job.status == "Pending" and job.description == "Planned maintenance, every 250 hours (Engine hours)."
    assert {m["To"] for m in outbox} == {"boss@acme.test", "boss2@acme.test", "cust@acme.test"}
    assert "due at 350 hours on its Engine hours (now 330 hours)" in Notification.query.filter_by(user_id=data["boss"], title="Service due").one().message
    read(client, mech(auth), meter["id"], 360)
    assert Job.query.filter_by(plan_id=plan["id"]).count() == 1
    assert Notification.query.filter_by(user_id=data["boss"], title="Service due").count() == 1
    page = client.get(f"/api/machines/{data['machine']}", headers=boss(auth)).get_json()["machine"]
    assert page["plans"][0]["state"] == "overdue"
    # The daily run leaves plans by reading alone.
    assert equipment.send_due_reminders() == {"maintenance_jobs": 0, "service_due_reminders": 0}


def test_completing_the_job_moves_the_next_reading_on(client, auth, data):
    meter = add_meter(client, auth, data)
    read(client, boss(auth), meter["id"], 100)
    plan = plan_by_reading(client, auth, data, meter["id"])
    read(client, boss(auth), meter["id"], 345)
    job = Job.query.filter_by(plan_id=plan["id"]).one()
    job.mechanic_id, job.status = data["mechanic"], "Assigned"
    db.session.commit()
    assert client.patch(f"/api/jobs/{job.id}", headers=mech(auth), json={"status": "In Progress"}).status_code == 200
    entry = client.get(f"/api/jobs/{job.id}", headers=mech(auth)).get_json()["job"]["entries"][0]
    client.patch(f"/api/jobs/{job.id}/entries/{entry['id']}", headers=mech(auth), json={"work_done": "Oil and filters"})
    read(client, mech(auth), meter["id"], 352, job_id=job.id)
    assert client.patch(f"/api/jobs/{job.id}", headers=mech(auth), json={"status": "Completed", **SIGNED}).status_code == 200
    saved = db.session.get(MaintenancePlan, plan["id"])
    assert saved.next_reading == 602 and saved.reminded_reading is None and saved.next_due is None
    assert MeterReading.query.filter_by(job_id=job.id).count() == 1


def test_a_reset_keeps_the_distance_to_go(client, auth, data):
    meter = add_meter(client, auth, data)
    read(client, boss(auth), meter["id"], 1000)
    plan = plan_by_reading(client, auth, data, meter["id"], next_reading="1200")
    read(client, boss(auth), meter["id"], 0, reset=True)
    assert db.session.get(MaintenancePlan, plan["id"]).next_reading == 200


def test_whichever_comes_first(client, auth, data, outbox):
    meter = add_meter(client, auth, data)
    read(client, boss(auth), meter["id"], 10)
    today = date.today()
    response = client.post(
        f"/api/machines/{data['machine']}/plans",
        headers=boss(auth),
        json={
            "title": "Service",
            "trigger": "either",
            "every": 3,
            "unit": "months",
            "next_due": (today + timedelta(days=2)).isoformat(),
            "meter_id": meter["id"],
            "every_reading": 250,
        },
    )
    assert response.status_code == 201, response.get_json()
    plan = response.get_json()["machine"]["plans"][0]
    # The date comes first: the daily run makes its job.
    assert equipment.send_due_reminders()["maintenance_jobs"] == 1
    # The reading reaching it later doesn't make a second job while that one is open.
    read(client, boss(auth), meter["id"], 300)
    assert Job.query.filter_by(plan_id=plan["id"]).count() == 1
    # Marking it done moves both on.
    assert client.patch(f"/api/plans/{plan['id']}", headers=boss(auth), json={"done_on": today.isoformat()}).status_code == 200
    saved = db.session.get(MaintenancePlan, plan["id"])
    assert saved.next_due == equipment.add_interval(today, 3, "months") and saved.next_reading == 550


def test_plans_by_reading_are_checked(client, auth, data):
    url = f"/api/machines/{data['machine']}/plans"
    meter = add_meter(client, auth, data)
    other = client.post(f"/api/machines/{data['other_machine']}/meters", headers=auth("boss@other.test"), json={"name": "Hours", "unit": "hours"})
    other_meter = other.get_json()["machine"]["meters"][0]["id"]
    assert client.post(url, headers=boss(auth), json={"title": "X", "trigger": "reading", "every_reading": 10}).status_code == 400
    assert client.post(url, headers=boss(auth), json={"title": "X", "trigger": "reading", "meter_id": other_meter, "every_reading": 10}).status_code == 404
    assert client.post(url, headers=boss(auth), json={"title": "X", "trigger": "reading", "meter_id": meter["id"], "every_reading": 0}).status_code == 400
    assert client.post(url, headers=boss(auth), json={"title": "X", "trigger": "either", "meter_id": meter["id"], "every_reading": 5}).status_code == 400
    assert client.post(url, headers=boss(auth), json={"title": "X", "trigger": "sometimes"}).status_code == 400
    # Date plans work as before.
    assert client.post(url, headers=boss(auth), json={"title": "Oil", "every": 1, "unit": "months", "next_due": "2027-01-01"}).status_code == 201


def test_switching_a_plan_to_reading_only_clears_its_date(client, auth, data):
    meter = add_meter(client, auth, data)
    created = client.post(f"/api/machines/{data['machine']}/plans", headers=boss(auth), json={"title": "Oil", "every": 1, "unit": "months", "next_due": "2027-01-01"})
    plan = created.get_json()["machine"]["plans"][0]
    response = client.patch(f"/api/plans/{plan['id']}", headers=boss(auth), json={"trigger": "reading", "meter_id": meter["id"], "every_reading": 100})
    assert response.status_code == 200, response.get_json()
    updated = response.get_json()["machine"]["plans"][0]
    assert updated["next_due"] is None and updated["every"] is None and updated["next_reading"] == "100"


def test_equipment_with_readings_keeps_its_history(client, auth, data):
    from app.models import Machine

    machine = Machine(name="Spare", serial_no="SP-1", customer_id=data["acme_customer"], company_id=data["acme"])
    db.session.add(machine)
    db.session.commit()
    created = client.post(f"/api/machines/{machine.id}/meters", headers=boss(auth), json={"name": "Hours", "unit": "hours"})
    meter_id = created.get_json()["machine"]["meters"][0]["id"]
    read(client, boss(auth), meter_id, 5)
    assert client.delete(f"/api/machines/{machine.id}", headers=boss(auth)).status_code == 409
