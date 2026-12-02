"""Failure codes on jobs, equipment downtime, and the reliability report (Business plan)."""
from datetime import date, timedelta

import pytest

from app import db
from app.models import Company, Job, Machine, Subscription
from app.models.reliability import Downtime, FailureCode
from app.services.reliability import report
from app.utils.time import utcnow
from conftest import SIGNED


def boss(auth):
    return auth("boss@acme.test")


def mech(auth):
    return auth("mech@acme.test")


def plan(data, name):
    db.session.add(Subscription(company_id=data["acme"], plan=name, interval="month", status="active"))
    db.session.commit()


@pytest.fixture
def business(data):
    plan(data, "business")


def codes(client, auth):
    response = client.get("/api/failure-codes", headers=mech(auth))
    assert response.status_code == 200, response.get_json()
    return response.get_json()["codes"]


def test_companies_start_from_the_starter_list(client, auth, data, business):
    listed = codes(client, auth)
    assert [code["label"] for code in listed["cause"]][:2] == ["Wear and tear", "Missed maintenance"]
    assert len(listed["problem"]) == 7 and len(listed["action"]) == 7
    # Only once.
    codes(client, auth)
    assert FailureCode.query.filter_by(company_id=data["acme"]).count() == 21


def test_the_starter_list_is_in_the_companys_language(client, auth, data, business):
    db.session.get(Company, data["acme"]).language = "sw"
    db.session.commit()
    assert codes(client, auth)["cause"][0]["label"] == "Uchakavu"


def test_managers_edit_the_list(client, auth, data, business):
    listed = codes(client, auth)
    added = client.post("/api/failure-codes", headers=boss(auth), json={"kind": "cause", "label": "Rodents"})
    assert added.status_code == 201
    assert added.get_json()["codes"]["cause"][-1]["label"] == "Rodents"
    assert client.post("/api/failure-codes", headers=boss(auth), json={"kind": "cause", "label": "rodents"}).status_code == 409
    assert client.post("/api/failure-codes", headers=boss(auth), json={"kind": "mood", "label": "Sad"}).status_code == 400
    assert client.post("/api/failure-codes", headers=mech(auth), json={"kind": "cause", "label": "X"}).status_code == 403
    first = listed["problem"][0]["id"]
    renamed = client.patch(f"/api/failure-codes/{first}", headers=boss(auth), json={"label": "Does not start", "active": False})
    assert renamed.get_json()["codes"]["problem"][0] == {"id": first, "kind": "problem", "label": "Does not start", "active": False, "position": 0}
    assert client.patch(f"/api/failure-codes/{first}", headers=auth("boss@other.test"), json={"label": "x"}).status_code in (403, 404)


def test_business_plan_only(client, auth, data):
    plan(data, "professional")
    response = client.get("/api/failure-codes", headers=mech(auth))
    assert response.status_code == 403
    assert "Downtime and reliability reports" in response.get_json()["error"]
    assert client.get("/api/reliability", headers=boss(auth)).status_code == 403
    assert "failure" not in client.get(f"/api/jobs/{data['job']}", headers=mech(auth)).get_json()["job"]


def test_a_technician_codes_their_job(client, auth, data, business):
    listed = codes(client, auth)
    choice = {"problem": listed["problem"][1]["id"], "cause": listed["cause"][0]["id"], "action": listed["action"][0]["id"]}
    response = client.put(f"/api/jobs/{data['job']}/failure", headers=mech(auth), json=choice)
    assert response.status_code == 200, response.get_json()
    job = response.get_json()["job"]
    assert job["failure"]["cause"]["label"] == "Wear and tear"
    assert job["history"][-1]["action"] == "failure_coded"
    assert job["history"][-1]["note"] == "Overheating / Wear and tear / Replaced a part"
    # Clearing one.
    assert client.put(f"/api/jobs/{data['job']}/failure", headers=mech(auth), json={"action": None}).get_json()["job"]["failure"]["action"] is None


def test_codes_are_checked(client, auth, data, business):
    listed = codes(client, auth)
    url = f"/api/jobs/{data['job']}/failure"
    # A cause in the problem slot, an unknown ID, another technician's job.
    assert client.put(url, headers=mech(auth), json={"problem": listed["cause"][0]["id"]}).status_code == 404
    assert client.put(url, headers=mech(auth), json={"problem": 99999}).status_code == 404
    assert client.put(url, headers=auth("mech2@acme.test"), json={"problem": listed["problem"][0]["id"]}).status_code == 404
    # A switched-off code can't be picked anew.
    off = listed["problem"][2]["id"]
    client.patch(f"/api/failure-codes/{off}", headers=boss(auth), json={"active": False})
    assert client.put(url, headers=mech(auth), json={"problem": off}).status_code == 404
    assert client.put(url, headers=auth("cust@acme.test"), json={"problem": listed["problem"][0]["id"]}).status_code == 403


def test_downtime_down_and_up(client, auth, data, business):
    url = f"/api/machines/{data['machine']}/downtime"
    down = client.post(url, headers=mech(auth), json={"note": "Tripped the breaker", "job_id": data["job"]})
    assert down.status_code == 201, down.get_json()
    [period] = down.get_json()["downtime"]
    assert period["ended_at"] is None and period["recorded_by"] == "Mech One" and period["job_id"] == data["job"]
    assert client.post(url, headers=mech(auth), json={}).status_code == 409
    sheet = client.get(f"/api/jobs/{data['job']}", headers=mech(auth)).get_json()["job"]
    assert sheet["machine_down"]["id"] == period["id"]
    up = client.patch(f"/api/downtime/{period['id']}", headers=mech(auth), json={"up": True})
    assert up.status_code == 200
    assert up.get_json()["downtime"][0]["ended_by"] == "Mech One"
    # A technician can't change it afterwards; a manager can correct it.
    assert client.patch(f"/api/downtime/{period['id']}", headers=mech(auth), json={"note": "x"}).status_code == 403
    start = (utcnow() - timedelta(hours=5)).isoformat()
    corrected = client.patch(f"/api/downtime/{period['id']}", headers=boss(auth), json={"started_at": start})
    assert corrected.get_json()["downtime"][0]["hours"] == pytest.approx(5, abs=0.1)
    # The equipment page lists it, for staff only.
    assert client.get(f"/api/machines/{data['machine']}", headers=boss(auth)).get_json()["machine"]["downtime"][0]["id"] == period["id"]
    assert "downtime" not in client.get(f"/api/machines/{data['machine']}", headers=auth("cust@acme.test")).get_json()["machine"]


def test_downtime_is_checked(client, auth, data, business):
    url = f"/api/machines/{data['machine']}/downtime"
    assert client.post(url, headers=auth("cust@acme.test"), json={}).status_code == 403
    assert client.post(url, headers=auth("mech2@acme.test"), json={}).status_code == 404
    assert client.post(url, headers=auth("boss@other.test"), json={}).status_code == 404
    period = client.post(url, headers=boss(auth), json={}).get_json()["downtime"][0]
    early = (utcnow() - timedelta(days=1)).isoformat()
    assert client.patch(f"/api/downtime/{period['id']}", headers=boss(auth), json={"ended_at": early}).status_code == 400
    future = (utcnow() + timedelta(days=1)).isoformat()
    assert client.patch(f"/api/downtime/{period['id']}", headers=boss(auth), json={"ended_at": future}).status_code == 400
    # Overlapping periods are refused.
    client.patch(f"/api/downtime/{period['id']}", headers=boss(auth), json={"up": True})
    overlapping = client.post(url, headers=boss(auth), json={"started_at": (utcnow() - timedelta(seconds=30)).isoformat()})
    assert overlapping.status_code == 409


def test_equipment_with_downtime_keeps_its_history(client, auth, data, business):
    machine = Machine(name="Spare", serial_no="SP-2", customer_id=data["acme_customer"], company_id=data["acme"])
    db.session.add(machine)
    db.session.commit()
    client.post(f"/api/machines/{machine.id}/downtime", headers=boss(auth), json={})
    assert client.delete(f"/api/machines/{machine.id}", headers=boss(auth)).status_code == 409


def add_period(data, machine_id, start, hours=None):
    period = Downtime(company_id=data["acme"], machine_id=machine_id, started_at=start, ended_at=start + timedelta(hours=hours) if hours else None)
    db.session.add(period)
    db.session.commit()
    return period


def test_the_report_numbers(app, data):
    company = db.session.get(Company, data["acme"])
    company.timezone = "UTC"
    machine = db.session.get(Machine, data["machine"])
    machine.equipment_type = "Generator"
    pump = Machine(name="Pump", serial_no="P-1", customer_id=data["acme_customer"], company_id=data["acme"], equipment_type="Pump")
    db.session.add(pump)
    db.session.commit()
    start = date(2026, 1, 1)
    end = date(2026, 1, 10)  # 240 hours
    base = utcnow().replace(year=2026, month=1, day=2, hour=0, minute=0, second=0, microsecond=0)
    add_period(data, machine.id, base, 4)
    add_period(data, machine.id, base + timedelta(days=3), 8)
    # Started before the range: its hours inside count, but it isn't a failure in the range.
    add_period(data, pump.id, base - timedelta(days=2), 30)
    result = report(company, start, end, now=base + timedelta(days=30))
    generator = next(row for row in result["equipment"] if row["name"] == "Generator")
    assert generator["failures"] == 2 and generator["downtime_hours"] == 12
    assert generator["mttr_hours"] == 6 and generator["mtbf_hours"] == 114  # (240 - 12) / 2
    pump_row = next(row for row in result["equipment"] if row["name"] == "Pump")
    assert pump_row["failures"] == 0 and pump_row["downtime_hours"] == 6 and pump_row["mtbf_hours"] is None
    assert [row["name"] for row in result["top_failing"]] == ["Generator"]
    types = {row["equipment_type"]: row for row in result["by_type"]}
    assert types["Generator"]["failures"] == 2 and types["Pump"]["downtime_hours"] == 6
    assert result["totals"]["failures"] == 2 and result["totals"]["downtime_hours"] == 18


def test_an_open_period_counts_up_to_now(app, data):
    company = db.session.get(Company, data["acme"])
    company.timezone = "UTC"
    db.session.commit()
    # Midday, so the three hours don't reach back past midnight (and get cut off at the start of the day).
    now = utcnow().replace(hour=12, minute=0, second=0, microsecond=0)
    add_period(data, data["machine"], now - timedelta(hours=3))
    result = report(company, now.date(), now.date(), now=now)
    assert result["equipment"][0]["downtime_hours"] == pytest.approx(3, abs=0.1)
    assert result["equipment"][0]["mttr_hours"] is None


def test_common_causes_come_from_completed_jobs(client, auth, data, business):
    listed = codes(client, auth)
    cause = listed["cause"][0]["id"]
    client.put(f"/api/jobs/{data['job']}/failure", headers=mech(auth), json={"cause": cause, "problem": listed["problem"][0]["id"]})
    assert client.patch(f"/api/jobs/{data['job']}", headers=mech(auth), json={"status": "In Progress"}).status_code == 200
    entry = client.get(f"/api/jobs/{data['job']}", headers=mech(auth)).get_json()["job"]["entries"][0]
    client.patch(f"/api/jobs/{data['job']}/entries/{entry['id']}", headers=mech(auth), json={"work_done": "Fixed"})
    assert client.patch(f"/api/jobs/{data['job']}", headers=mech(auth), json={"status": "Completed", **SIGNED}).status_code == 200
    result = client.get("/api/reliability", headers=boss(auth)).get_json()["reliability"]
    assert result["causes"] == [{"label": "Wear and tear", "count": 1}]
    assert result["problems"] == [{"label": "Won't start", "count": 1}] and result["coded_jobs"] == 1


def test_the_report_and_its_exports(client, auth, data, business):
    client.post(f"/api/machines/{data['machine']}/downtime", headers=boss(auth), json={"started_at": (utcnow() - timedelta(hours=2)).isoformat()})
    data_out = client.get("/api/reliability", headers=boss(auth)).get_json()["reliability"]
    assert data_out["totals"]["failures"] == 1
    xlsx = client.get("/api/reliability/export.xlsx", headers=boss(auth))
    assert xlsx.status_code == 200 and xlsx.data[:2] == b"PK"
    pdf = client.get("/api/reliability/export.pdf", headers=boss(auth))
    assert pdf.status_code == 200 and pdf.data[:4] == b"%PDF"
    assert client.get("/api/reliability/export.csv", headers=boss(auth)).status_code == 404
    assert client.get("/api/reliability?start=2026-05-01&end=2026-04-01", headers=boss(auth)).status_code == 400
    assert client.get("/api/reliability", headers=mech(auth)).status_code == 403


def test_the_report_is_company_scoped(client, auth, data, business):
    other = Machine.query.filter_by(id=data["other_machine"]).one()
    db.session.add(Downtime(company_id=other.company_id, machine_id=other.id, started_at=utcnow() - timedelta(hours=1)))
    db.session.commit()
    assert client.get("/api/reliability", headers=boss(auth)).get_json()["reliability"]["equipment"] == []


def test_deleting_a_job_keeps_its_downtime(client, auth, data, business):
    job = Job(title="New", description="x", company_id=data["acme"], machine_id=data["machine"], status="Pending")
    db.session.add(job)
    db.session.commit()
    client.post(f"/api/machines/{data['machine']}/downtime", headers=boss(auth), json={"job_id": job.id})
    assert client.delete(f"/api/jobs/{job.id}", headers=boss(auth)).status_code == 200
    assert Downtime.query.one().job_id is None


def test_the_starter_list_survives_two_requests_at_once(client, auth, data, business):
    """The second insert hits the unique (company, kind, label) and the list stays as it is."""
    from app.services.reliability import ensure_codes

    codes(client, auth)
    db.session.add(FailureCode(company_id=data["acme"], kind="cause", label="Wear and tear"))
    with pytest.raises(Exception):
        db.session.flush()
    db.session.rollback()
    ensure_codes(data["acme"])
    assert FailureCode.query.filter_by(company_id=data["acme"]).count() == 21
