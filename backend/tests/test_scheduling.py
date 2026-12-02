"""Smart scheduling: technicians' skills and certificates, job skills, suggestions and warnings."""
from datetime import date, timedelta

from app import db
from app.models import ChecklistTemplate, Job, Notification, Subscription
from app.models.skills import TechnicianSkill
from app.services.scheduling import required_skills, send_expiry_reminders
from app.utils.time import utcnow


def boss(auth):
    return auth("boss@acme.test")


def mech(auth):
    return auth("mech@acme.test")


def add_skill(client, auth, uid, name, **extra):
    response = client.post(f"/api/users/{uid}/skills", headers=boss(auth), json={"name": name, **extra})
    assert response.status_code == 201, response.get_json()
    return response.get_json()["skills"]


def job_type_needs(data, job_type, skills):
    db.session.add(ChecklistTemplate(company_id=data["acme"], job_type=job_type, skills=skills))
    db.session.commit()


def new_job(data, **fields):
    job = Job(title="Rewire panel", description="x", company_id=data["acme"], **{"status": "Pending", **fields})
    db.session.add(job)
    db.session.commit()
    return job


def test_managers_record_skills_and_certificates(client, auth, data):
    skills = add_skill(client, auth, data["mechanic"], "Electrical", reference="EPRA C-1234", expires_on="2027-03-31")
    assert skills == [{"id": skills[0]["id"], "name": "Electrical", "reference": "EPRA C-1234", "expires_on": "2027-03-31"}]
    assert client.post(f"/api/users/{data['mechanic']}/skills", headers=boss(auth), json={"name": "electrical"}).status_code == 409
    # A technician sees their own, not someone else's, and can't change them.
    assert client.get(f"/api/users/{data['mechanic']}/skills", headers=mech(auth)).get_json()["skills"][0]["name"] == "Electrical"
    assert client.get(f"/api/users/{data['mechanic2']}/skills", headers=mech(auth)).status_code == 404
    assert client.post(f"/api/users/{data['mechanic']}/skills", headers=mech(auth), json={"name": "Welding"}).status_code == 403
    # Only technicians of this company.
    assert client.post(f"/api/users/{data['boss2']}/skills", headers=boss(auth), json={"name": "X"}).status_code == 404
    assert client.post(f"/api/users/{data['other_mechanic']}/skills", headers=boss(auth), json={"name": "X"}).status_code == 404
    renewed = client.patch(f"/api/skills/{skills[0]['id']}", headers=boss(auth), json={"expires_on": "2028-03-31"})
    assert renewed.get_json()["skills"][0]["expires_on"] == "2028-03-31"
    assert client.patch(f"/api/skills/{skills[0]['id']}", headers=auth("boss@other.test"), json={"name": "X"}).status_code in (403, 404)
    assert client.delete(f"/api/skills/{skills[0]['id']}", headers=boss(auth)).get_json()["skills"] == []


def test_skills_need_a_plan_with_smart_scheduling(client, auth, data):
    db.session.add(Subscription(company_id=data["acme"], plan="starter", interval="month", status="active"))
    db.session.commit()
    assert client.post(f"/api/users/{data['mechanic']}/skills", headers=boss(auth), json={"name": "X"}).status_code == 403
    assert client.get(f"/api/jobs/{data['job']}/suggestions", headers=boss(auth)).status_code == 403


def test_a_job_needs_its_services_and_its_job_types_skills(client, auth, data):
    from app.models import ServiceTemplate

    service = ServiceTemplate(company_id=data["acme"], name="Panel upgrade", skills=["Electrical", "Working at height"], booking="direct", duration_minutes=60)
    db.session.add(service)
    job_type_needs(data, "Repair", ["electrical", "Welding"])
    job = new_job(data, service_id=service.id, job_type="repair")
    assert required_skills(job) == ["Electrical", "Working at height", "Welding"]


def test_job_types_carry_skills(client, auth, data):
    created = client.post("/api/checklists", headers=boss(auth), json={"job_type": "Gas repair", "items": [{"label": "Leak test", "required": True}], "skills": ["Gas Safe"]})
    assert created.status_code == 201, created.get_json()
    assert created.get_json()["checklist"]["skills"] == ["Gas Safe"]
    updated = client.patch(f"/api/checklists/{created.get_json()['checklist']['id']}", headers=boss(auth), json={"skills": ["Gas Safe", "Plumbing"]})
    assert updated.get_json()["checklist"]["skills"] == ["Gas Safe", "Plumbing"]
    assert client.patch(f"/api/checklists/{created.get_json()['checklist']['id']}", headers=boss(auth), json={"skills": "Gas"}).status_code == 400


def test_suggestions_rank_skills_first_with_reasons(client, auth, data):
    job_type_needs(data, "Electrical", ["Electrical"])
    job = new_job(data, job_type="Electrical")
    add_skill(client, auth, data["mechanic2"], "Electrical")
    response = client.get(f"/api/jobs/{job.id}/suggestions", headers=boss(auth))
    assert response.status_code == 200, response.get_json()
    result = response.get_json()["suggestions"]
    assert result["required_skills"] == ["Electrical"]
    first, second = result["technicians"]
    # Mech Two has the skill; Mech One (clocked in, one open job) doesn't, so comes second.
    assert first["name"] == "Mech Two" and first["missing_skills"] == [] and "Has every skill needed" in first["reasons"]
    assert second["name"] == "Mech One" and second["missing_skills"] == ["Electrical"]
    assert "Missing: Electrical" in second["reasons"] and "Clocked in" in second["reasons"] and "1 open job" in second["reasons"]
    assert client.get(f"/api/jobs/{job.id}/suggestions", headers=mech(auth)).status_code == 403
    assert client.get(f"/api/jobs/{job.id}/suggestions", headers=auth("boss@other.test")).status_code == 404


def test_an_expired_certificate_doesnt_count(client, auth, data):
    job_type_needs(data, "Gas", ["Gas Safe"])
    job = new_job(data, job_type="Gas", due_date=date.today())
    add_skill(client, auth, data["mechanic"], "Gas Safe", expires_on=(date.today() - timedelta(days=1)).isoformat())
    mech_one = next(row for row in client.get(f"/api/jobs/{job.id}/suggestions", headers=boss(auth)).get_json()["suggestions"]["technicians"] if row["name"] == "Mech One")
    assert mech_one["missing_skills"] == ["Gas Safe"] and "Expired: Gas Safe" in mech_one["reasons"]


def test_a_clash_at_a_booked_visit_ranks_lower(client, auth, data):
    start = utcnow().replace(microsecond=0) + timedelta(days=1)
    new_job(data, mechanic_id=data["mechanic2"], status="Assigned", scheduled_start=start, scheduled_end=start + timedelta(hours=2))
    job = new_job(data, scheduled_start=start + timedelta(hours=1), scheduled_end=start + timedelta(hours=3))
    rows = client.get(f"/api/jobs/{job.id}/suggestions", headers=boss(auth)).get_json()["suggestions"]["technicians"]
    assert rows[0]["name"] == "Mech One" and "Free at that time" in rows[0]["reasons"]
    assert any(reason.startswith("Busy then: Rewire panel") for reason in rows[1]["reasons"])


def test_assigning_someone_without_the_skill_is_allowed_with_a_warning(client, auth, data):
    job_type_needs(data, "Electrical", ["Electrical"])
    job = new_job(data, job_type="Electrical")
    response = client.patch(f"/api/jobs/{job.id}", headers=boss(auth), json={"mechanic_id": data["mechanic"]})
    assert response.status_code == 200
    assert response.get_json()["warning"] == "Mech One doesn't have every skill this job needs: Electrical."
    add_skill(client, auth, data["mechanic2"], "Electrical")
    assert "warning" not in client.patch(f"/api/jobs/{job.id}", headers=boss(auth), json={"mechanic_id": data["mechanic2"]}).get_json()
    created = client.post("/api/jobs", headers=boss(auth), json={"title": "Fix lights", "description": "x", "job_type": "Electrical", "mechanic_id": data["mechanic"]})
    assert created.status_code == 201 and "Electrical" in created.get_json()["warning"]


def test_certificate_reminders_go_once(client, auth, data, app):
    outbox = app.extensions["email"].outbox
    outbox.clear()
    add_skill(client, auth, data["mechanic"], "Gas Safe", expires_on=(date.today() + timedelta(days=10)).isoformat())
    add_skill(client, auth, data["mechanic"], "First aid", expires_on=(date.today() + timedelta(days=200)).isoformat())
    assert send_expiry_reminders() == {"certificate_reminders": 1}
    assert send_expiry_reminders() == {"certificate_reminders": 0}
    mine = Notification.query.filter_by(user_id=data["mechanic"], title="Certificate expiring").one()
    assert mine.message.startswith("Your Gas Safe expires on")
    assert Notification.query.filter_by(user_id=data["boss"], title="Certificate expiring").count() == 1
    assert [message["To"] for message in outbox] == ["mech@acme.test"]
    # Renewing it starts over: a new date gets its own reminder later.
    skill = TechnicianSkill.query.filter_by(name="Gas Safe").one()
    client.patch(f"/api/skills/{skill.id}", headers=boss(auth), json={"expires_on": (date.today() + timedelta(days=20)).isoformat()})
    assert send_expiry_reminders() == {"certificate_reminders": 1}


def test_removing_a_technician_removes_their_skills(client, auth, data):
    add_skill(client, auth, data["mechanic2"], "Welding")
    assert client.delete(f"/api/users/{data['mechanic2']}", headers=boss(auth)).status_code == 200
    assert TechnicianSkill.query.count() == 0


def test_a_technician_away_that_day_is_ranked_last_and_warned_about(client, data, auth):
    boss, mech = auth("boss@acme.test"), auth("mech@acme.test")
    day = "2026-09-01"  # the fixture job's due date; the leave runs on past today so it is still listed
    until = (utcnow().date() + timedelta(days=30)).isoformat()
    assert client.post("/api/time-off", json={"user_id": data["mechanic"], "start_on": day, "end_on": until, "reason": "Leave"}, headers=mech).status_code == 201  # their own
    assert client.post("/api/time-off", json={"user_id": data["mechanic2"], "start_on": "2026-09-05", "end_on": "2026-09-01"}, headers=boss).status_code == 400
    rows = client.get(f"/api/jobs/{data['job']}/suggestions", headers=boss).get_json()["suggestions"]["technicians"]
    assert rows[-1]["id"] == data["mechanic"] and rows[-1]["away"] is True and "Away that day" in rows[-1]["reasons"]
    reassigned = client.patch(f"/api/jobs/{data['job']}", json={"mechanic_id": data["mechanic"]}, headers=boss)
    assert reassigned.status_code == 200 and "away" in (reassigned.get_json().get("warning") or "")
    # Managers see everyone's; a technician only their own; others' are not theirs to remove.
    assert len(client.get("/api/time-off", headers=boss).get_json()["time_off"]) >= 1
    row_id = client.get("/api/time-off", headers=mech).get_json()["time_off"][0]["id"]
    assert client.delete(f"/api/time-off/{row_id}", headers=auth("mech2@acme.test")).status_code == 404
    assert client.delete(f"/api/time-off/{row_id}", headers=auth("boss@other.test")).status_code == 404
    assert client.delete(f"/api/time-off/{row_id}", headers=mech).status_code == 200
