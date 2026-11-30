"""Crew jobs (a lead and crew members), internal notes and @mentions."""
from app import db
from app.models import Job, Notification, Shift, Subscription, WorkEntry
from app.models.crew import JobCrewMember
from datetime import timedelta

from app.utils.time import utcnow
from conftest import SIGNED, make_user


def boss(auth):
    return auth("boss@acme.test")


def lead(auth):
    return auth("mech@acme.test")


def crew(auth):
    return auth("mech2@acme.test")


def clock_in(data, key="mechanic2"):
    db.session.add(Shift(company_id=data["acme"], user_id=data[key], clocked_in_at=utcnow()))
    db.session.commit()


def set_crew(client, auth, data, ids, job=None):
    return client.put(f"/api/jobs/{job or data['job']}/crew", headers=boss(auth), json={"crew": ids})


def detail(client, headers, job_id):
    response = client.get(f"/api/jobs/{job_id}", headers=headers)
    assert response.status_code == 200, response.get_json()
    return response.get_json()["job"]


def test_a_boss_adds_a_crew_and_they_are_told(client, auth, data):
    response = set_crew(client, auth, data, [data["mechanic2"]])
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["job"]["crew"] == [{"id": data["mechanic2"], "name": "Mech Two"}]
    assert Notification.query.filter_by(user_id=data["mechanic2"], title="Added to a crew").count() == 1
    # The lead in the list stays out of the crew, and sending it again changes nothing.
    assert set_crew(client, auth, data, [data["mechanic2"], data["mechanic"]]).status_code == 200
    assert JobCrewMember.query.count() == 1
    history = detail(client, boss(auth), data["job"])["history"]
    assert [event["action"] for event in history].count("crew_added") == 1


def test_crew_members_see_the_job_in_their_list(client, auth, data):
    assert data["job"] not in [job["id"] for job in client.get("/api/jobs", headers=crew(auth)).get_json()["jobs"]]
    set_crew(client, auth, data, [data["mechanic2"]])
    jobs = client.get("/api/jobs", headers=crew(auth)).get_json()["jobs"]
    assert [job["id"] for job in jobs] == [data["job"]]
    assert jobs[0]["crew"][0]["id"] == data["mechanic2"]
    # And the job's equipment page.
    assert client.get(f"/api/machines/{data['machine']}", headers=crew(auth)).status_code == 200


def test_only_technicians_of_this_company_join_a_crew(client, auth, data):
    assert set_crew(client, auth, data, [data["boss2"]]).status_code == 400
    assert set_crew(client, auth, data, [data["other_mechanic"]]).status_code == 404
    assert set_crew(client, auth, data, ["x"]).status_code == 400
    assert client.put(f"/api/jobs/{data['job']}/crew", headers=crew(auth), json={"crew": []}).status_code == 403
    assert client.put(f"/api/jobs/{data['job']}/crew", headers=auth("boss@other.test"), json={"crew": []}).status_code == 404


def test_crews_need_a_plan_that_has_them(client, auth, data):
    db.session.add(Subscription(company_id=data["acme"], plan="starter", interval="month", status="active"))
    db.session.commit()
    response = set_crew(client, auth, data, [data["mechanic2"]])
    assert response.status_code == 403
    assert "Crew jobs" in response.get_json()["error"]


def test_a_crew_needs_a_lead(client, auth, data):
    job = Job(title="Unassigned", description="x", company_id=data["acme"], status="Pending")
    db.session.add(job)
    db.session.commit()
    assert set_crew(client, auth, data, [data["mechanic2"]], job=job.id).status_code == 409


def test_only_the_lead_moves_the_status(client, auth, data):
    set_crew(client, auth, data, [data["mechanic2"]])
    response = client.patch(f"/api/jobs/{data['job']}", headers=crew(auth), json={"status": "In Progress"})
    assert response.status_code == 403
    assert "lead technician" in response.get_json()["error"]


def test_each_crew_member_clocks_their_own_time(client, auth, data):
    set_crew(client, auth, data, [data["mechanic2"]])
    clock_in(data)
    # Not before the lead starts the job.
    assert client.post(f"/api/jobs/{data['job']}/crew-time/start", headers=crew(auth)).status_code == 409
    assert client.patch(f"/api/jobs/{data['job']}", headers=lead(auth), json={"status": "In Progress"}).status_code == 200
    started = client.post(f"/api/jobs/{data['job']}/crew-time/start", headers=crew(auth))
    assert started.status_code == 200, started.get_json()
    assert started.get_json()["job"]["my_timer_running"] is True
    assert WorkEntry.query.filter_by(job_id=data["job"], ended_at=None).count() == 2
    # Starting twice keeps one running entry.
    client.post(f"/api/jobs/{data['job']}/crew-time/start", headers=crew(auth))
    assert WorkEntry.query.filter_by(mechanic_id=data["mechanic2"], ended_at=None).count() == 1
    # Stopping their own leaves the lead's running.
    stopped = client.post(f"/api/jobs/{data['job']}/crew-time/stop", headers=crew(auth)).get_json()["job"]
    assert stopped["my_timer_running"] is False and stopped["timer_running"] is True
    # The lead's time follows the job's status, not these buttons.
    assert client.post(f"/api/jobs/{data['job']}/crew-time/start", headers=lead(auth)).status_code == 409


def test_pausing_the_job_stops_everyone(client, auth, data):
    set_crew(client, auth, data, [data["mechanic2"]])
    clock_in(data)
    client.patch(f"/api/jobs/{data['job']}", headers=lead(auth), json={"status": "In Progress"})
    client.post(f"/api/jobs/{data['job']}/crew-time/start", headers=crew(auth))
    client.patch(f"/api/jobs/{data['job']}", headers=lead(auth), json={"status": "Paused"})
    assert WorkEntry.query.filter_by(job_id=data["job"], ended_at=None).count() == 0


def test_a_crew_member_needs_to_be_clocked_in(client, auth, data):
    set_crew(client, auth, data, [data["mechanic2"]])
    client.patch(f"/api/jobs/{data['job']}", headers=lead(auth), json={"status": "In Progress"})
    response = client.post(f"/api/jobs/{data['job']}/crew-time/start", headers=crew(auth))
    assert response.status_code == 409
    assert "Clock in" in response.get_json()["error"]


def test_clocking_out_stops_a_crew_members_time(client, auth, data):
    set_crew(client, auth, data, [data["mechanic2"]])
    clock_in(data)
    client.patch(f"/api/jobs/{data['job']}", headers=lead(auth), json={"status": "In Progress"})
    client.post(f"/api/jobs/{data['job']}/crew-time/start", headers=crew(auth))
    assert client.post("/api/shifts/clock-out", headers=crew(auth), json={}).status_code == 200
    assert WorkEntry.query.filter_by(mechanic_id=data["mechanic2"], ended_at=None).count() == 0
    # The lead's job carries on.
    assert db.session.get(Job, data["job"]).status == "In Progress"


def test_crew_time_entries_may_overlap_each_other(client, auth, data):
    """Two people working side by side each have their own hours."""
    set_crew(client, auth, data, [data["mechanic2"]])
    clock_in(data)
    client.patch(f"/api/jobs/{data['job']}", headers=lead(auth), json={"status": "In Progress"})
    start = utcnow() - timedelta(minutes=30)
    response = client.post(
        f"/api/jobs/{data['job']}/entries",
        headers=crew(auth),
        json={"started_at": start.isoformat(), "ended_at": (start + timedelta(minutes=20)).isoformat(), "work_done": "Held the ladder"},
    )
    assert response.status_code == 201, response.get_json()
    # But one person's own entries still can't overlap.
    again = client.post(
        f"/api/jobs/{data['job']}/entries",
        headers=crew(auth),
        json={"started_at": (start + timedelta(minutes=10)).isoformat(), "ended_at": (start + timedelta(minutes=25)).isoformat()},
    )
    assert again.status_code == 409


def test_crew_members_work_the_worksheet_and_the_lead_completes(client, auth, data):
    set_crew(client, auth, data, [data["mechanic2"]])
    clock_in(data)
    client.patch(f"/api/jobs/{data['job']}", headers=lead(auth), json={"status": "In Progress"})
    part = client.post(f"/api/jobs/{data['job']}/parts", headers=crew(auth), json={"name": "Fan belt", "quantity": 1})
    assert part.status_code == 201
    entry = detail(client, lead(auth), data["job"])["entries"][0]
    client.patch(f"/api/jobs/{data['job']}/entries/{entry['id']}", headers=lead(auth), json={"work_done": "Replaced belt"})
    done = client.patch(f"/api/jobs/{data['job']}", headers=lead(auth), json={"status": "Completed", **SIGNED})
    assert done.status_code == 200, done.get_json()


def test_taking_someone_off_the_crew_stops_their_time_and_access(client, auth, data):
    set_crew(client, auth, data, [data["mechanic2"]])
    clock_in(data)
    client.patch(f"/api/jobs/{data['job']}", headers=lead(auth), json={"status": "In Progress"})
    client.post(f"/api/jobs/{data['job']}/crew-time/start", headers=crew(auth))
    assert set_crew(client, auth, data, []).status_code == 200
    assert WorkEntry.query.filter_by(mechanic_id=data["mechanic2"], ended_at=None).count() == 0
    # Their time stays on the worksheet.
    assert WorkEntry.query.filter_by(mechanic_id=data["mechanic2"]).count() == 1
    assert client.get(f"/api/jobs/{data['job']}", headers=crew(auth)).status_code == 404
    response = client.post(f"/api/jobs/{data['job']}/parts", headers=crew(auth), json={"name": "Bolt"})
    assert response.status_code == 409
    assert "crew" in response.get_json()["error"]
    assert Notification.query.filter_by(user_id=data["mechanic2"], title="Taken off a crew").count() == 1


def test_a_crew_member_made_lead_leaves_the_crew(client, auth, data):
    set_crew(client, auth, data, [data["mechanic2"]])
    response = client.patch(f"/api/jobs/{data['job']}", headers=boss(auth), json={"mechanic_id": data["mechanic2"]})
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["job"]["crew"] == []


def test_the_lead_cant_be_unassigned_while_there_is_a_crew(client, auth, data):
    set_crew(client, auth, data, [data["mechanic2"]])
    assert client.patch(f"/api/jobs/{data['job']}", headers=boss(auth), json={"mechanic_id": None}).status_code == 409


def test_a_finished_jobs_crew_is_fixed(client, auth, data):
    db.session.get(Job, data["job"]).status = "Cancelled"
    db.session.commit()
    assert set_crew(client, auth, data, [data["mechanic2"]]).status_code == 409


def test_removing_a_technician_takes_them_off_open_crews(client, auth, data):
    set_crew(client, auth, data, [data["mechanic2"]])
    response = client.delete(f"/api/users/{data['mechanic2']}", headers=boss(auth))
    assert response.status_code == 200, response.get_json()
    assert JobCrewMember.query.count() == 0


# ---------- Notes and mentions ----------


def test_job_notes_mention_colleagues_and_customers_never_see_them(client, auth, data):
    response = client.post(
        f"/api/jobs/{data['job']}/notes",
        headers=boss(auth),
        json={"note": "@Mech Two can you bring the long ladder?", "mentions": [data["mechanic2"], data["boss"]]},
    )
    assert response.status_code == 201, response.get_json()
    mentions = Notification.query.filter_by(type="mention").all()
    # The author is never notified of their own mention.
    assert [(n.user_id, n.title) for n in mentions] == [(data["mechanic2"], "You were mentioned")]
    assert mentions[0].message.startswith("Boss One mentioned you on Fix generator:") and "long ladder" in mentions[0].message
    customer_view = detail(client, auth("cust@acme.test"), data["job"])
    assert "history" not in customer_view
    assert "ladder" not in str(customer_view)


def test_mentions_are_checked(client, auth, data):
    url = f"/api/jobs/{data['job']}/notes"
    assert client.post(url, headers=boss(auth), json={"note": "Hi", "mentions": [data["other_mechanic"]]}).status_code == 404
    assert client.post(url, headers=boss(auth), json={"note": "Hi", "mentions": [data["customer"]]}).status_code == 404
    assert client.post(url, headers=boss(auth), json={"note": "Hi", "mentions": "everyone"}).status_code == 400
    assert Notification.query.filter_by(type="mention").count() == 0


def test_equipment_notes_are_for_staff_only(client, auth, data):
    url = f"/api/machines/{data['machine']}/notes"
    response = client.post(url, headers=lead(auth), json={"note": "Fuel gauge reads low", "mentions": [data["boss"]]})
    assert response.status_code == 201, response.get_json()
    assert response.get_json()["staff_notes"][0]["body"] == "Fuel gauge reads low"
    assert Notification.query.filter_by(user_id=data["boss"], type="mention").count() == 1
    assert client.get(f"/api/machines/{data['machine']}", headers=boss(auth)).get_json()["machine"]["staff_notes"][0]["user"] == "Mech One"
    customer_view = client.get(f"/api/machines/{data['machine']}", headers=auth("cust@acme.test")).get_json()["machine"]
    assert "staff_notes" not in customer_view and "Fuel gauge" not in str(customer_view)
    assert client.post(url, headers=auth("cust@acme.test"), json={"note": "x"}).status_code == 403
    # A technician with no job on it can't see it or write on it; nor can another company.
    assert client.post(url, headers=crew(auth), json={"note": "x"}).status_code == 404
    assert client.post(url, headers=auth("boss@other.test"), json={"note": "x"}).status_code == 404


def test_a_new_technician_can_be_mentioned(client, auth, data, app):
    from app.models import Company

    newcomer = make_user("New Tech", "new@acme.test", "mechanic", db.session.get(Company, data["acme"]))
    db.session.commit()
    response = client.post(f"/api/machines/{data['machine']}/notes", headers=boss(auth), json={"note": "Show New Tech", "mentions": [newcomer.id]})
    assert response.status_code == 201


def test_colleagues_lists_staff_to_mention(client, auth, data):
    people = client.get("/api/users/colleagues", headers=lead(auth)).get_json()["colleagues"]
    assert {person["name"] for person in people} == {"Boss One", "Boss Two", "Mech Two"}
    assert set(people[0]) == {"id", "name", "role"}
    assert client.get("/api/users/colleagues", headers=auth("cust@acme.test")).status_code == 403


def test_equipment_with_team_notes_can_still_be_deleted(client, auth, data):
    from app.models import Machine

    machine = Machine(name="Spare compressor", serial_no="SN-SPARE", customer_id=data["acme_customer"], company_id=data["acme"])
    db.session.add(machine)
    db.session.commit()
    client.post(f"/api/machines/{machine.id}/notes", headers=boss(auth), json={"note": "Never installed"})
    assert client.delete(f"/api/machines/{machine.id}", headers=boss(auth)).status_code == 200
