"""Custom fields on jobs, equipment and customers, and custom job statuses (Business plan)."""
import pytest

from app import db
from app.models import Job, Subscription
from app.models.custom import CustomField, CustomStatus
from conftest import SIGNED


def boss(auth):
    return auth("boss@acme.test")


def mech(auth):
    return auth("mech@acme.test")


@pytest.fixture
def business(data):
    db.session.add(Subscription(company_id=data["acme"], plan="business", interval="month", status="active"))
    db.session.commit()


def add_field(client, auth, **field):
    response = client.post("/api/custom/fields", headers=boss(auth), json=field)
    assert response.status_code == 201, response.get_json()
    return next(item for item in response.get_json()["fields"] if item["label"] == field["label"])


def add_status(client, auth, name, core):
    response = client.post("/api/custom/statuses", headers=boss(auth), json={"name": name, "core_status": core})
    assert response.status_code == 201, response.get_json()
    return next(item for item in response.get_json()["statuses"] if item["name"] == name)


def test_fields_are_checked(client, auth, data, business):
    url = "/api/custom/fields"
    assert client.post(url, headers=boss(auth), json={"entity": "job", "label": "PO number"}).status_code == 201
    assert client.post(url, headers=boss(auth), json={"entity": "job", "label": "po number"}).status_code == 409
    assert client.post(url, headers=boss(auth), json={"entity": "invoice", "label": "X"}).status_code == 400
    assert client.post(url, headers=boss(auth), json={"entity": "job", "label": "Shift", "kind": "choice"}).status_code == 400
    assert client.post(url, headers=boss(auth), json={"entity": "job", "label": "X", "kind": "colour"}).status_code == 400
    assert client.post(url, headers=mech(auth), json={"entity": "job", "label": "X"}).status_code == 403


def test_business_plan_only(client, auth, data):
    db.session.add(Subscription(company_id=data["acme"], plan="professional", interval="month", status="active"))
    db.session.commit()
    assert client.get("/api/custom", headers=boss(auth)).status_code == 403
    assert client.patch(f"/api/jobs/{data['job']}", headers=boss(auth), json={"custom": {}}).status_code == 403


def test_job_values_are_checked_saved_and_shown(client, auth, data, business):
    po = add_field(client, auth, entity="job", label="PO number")
    hours = add_field(client, auth, entity="job", label="Callout hours", kind="number")
    when = add_field(client, auth, entity="job", label="Permit expires", kind="date")
    shift = add_field(client, auth, entity="job", label="Shift", kind="choice", options=["Day", "Night"])
    url = f"/api/jobs/{data['job']}"
    for bad in ({str(hours["id"]): "lots"}, {str(when["id"]): "next week"}, {str(shift["id"]): "Evening"}, {"99999": "x"}):
        assert client.patch(url, headers=boss(auth), json={"custom": bad}).status_code in (400, 404), bad
    response = client.patch(url, headers=boss(auth), json={"custom": {str(po["id"]): "PO-77", str(hours["id"]): "2.5", str(when["id"]): "2027-01-31", str(shift["id"]): "Night"}})
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["job"]["custom"] == {str(po["id"]): "PO-77", str(hours["id"]): 2.5, str(when["id"]): "2027-01-31", str(shift["id"]): "Night"}
    detail = client.get(url, headers=boss(auth)).get_json()["job"]["custom_fields"]
    assert [(row["label"], row["value"]) for row in detail] == [("PO number", "PO-77"), ("Callout hours", 2.5), ("Permit expires", "2027-01-31"), ("Shift", "Night")]
    # Clearing one leaves the others.
    client.patch(url, headers=boss(auth), json={"custom": {str(po["id"]): ""}})
    assert str(po["id"]) not in db.session.get(Job, data["job"]).custom
    # Technicians see them but can't change them.
    assert len(client.get(url, headers=mech(auth)).get_json()["job"]["custom_fields"]) == 4
    assert client.patch(url, headers=mech(auth), json={"custom": {str(po["id"]): "x"}}).status_code == 403


def test_customers_only_see_fields_meant_for_them(client, auth, data, business):
    internal = add_field(client, auth, entity="equipment", label="Purchase price", kind="number")
    shown = add_field(client, auth, entity="equipment", label="Warranty until", kind="date", customer_visible=True)
    client.patch(f"/api/machines/{data['machine']}", headers=boss(auth), json={"custom": {str(internal["id"]): 9000, str(shown["id"]): "2027-06-30"}})
    page = client.get(f"/api/machines/{data['machine']}", headers=auth("cust@acme.test")).get_json()["machine"]
    assert page["custom_fields"] == [{"id": shown["id"], "label": "Warranty until", "kind": "date", "options": [], "value": "2027-06-30"}]
    assert "custom" not in page and "9000" not in str(page)
    listed = client.get("/api/machines", headers=auth("cust@acme.test")).get_json()["machines"]
    assert "custom" not in listed[0]


def test_customer_fields(client, auth, data, business):
    tier = add_field(client, auth, entity="customer", label="Contract tier", kind="choice", options=["Gold", "Silver"])
    assert client.patch(f"/api/customers/{data['acme_customer']}", headers=boss(auth), json={"custom": {str(tier["id"]): "Gold"}}).status_code == 200
    detail = client.get(f"/api/customers/{data['acme_customer']}", headers=boss(auth)).get_json()["customer"]
    assert detail["custom_fields"][0]["value"] == "Gold"
    # A job field can't be set on a customer.
    job_field = add_field(client, auth, entity="job", label="PO")
    assert client.patch(f"/api/customers/{data['acme_customer']}", headers=boss(auth), json={"custom": {str(job_field["id"]): "x"}}).status_code == 404


def test_jobs_filter_by_a_custom_field(client, auth, data, business):
    shift = add_field(client, auth, entity="job", label="Shift", kind="choice", options=["Day", "Night"])
    client.patch(f"/api/jobs/{data['job']}", headers=boss(auth), json={"custom": {str(shift["id"]): "Night"}})
    client.post("/api/jobs", headers=boss(auth), json={"title": "Day job", "description": "x", "custom": {str(shift["id"]): "Day"}})
    night = client.get(f"/api/jobs?field_{shift['id']}=night", headers=boss(auth)).get_json()["jobs"]
    assert [job["title"] for job in night] == ["Fix generator"]
    assert client.get("/api/jobs?field_99999=x", headers=boss(auth)).status_code == 404


def test_switching_a_field_off_hides_it_and_keeps_values(client, auth, data, business):
    po = add_field(client, auth, entity="job", label="PO number")
    client.patch(f"/api/jobs/{data['job']}", headers=boss(auth), json={"custom": {str(po["id"]): "PO-1"}})
    client.patch(f"/api/custom/fields/{po['id']}", headers=boss(auth), json={"active": False})
    assert client.get(f"/api/jobs/{data['job']}", headers=boss(auth)).get_json()["job"]["custom_fields"] == []
    assert db.session.get(Job, data["job"]).custom == {str(po["id"]): "PO-1"}


def test_a_custom_status_maps_onto_a_core_status(client, auth, data, business):
    waiting = add_status(client, auth, "Waiting for parts", "Paused")
    briefed = add_status(client, auth, "Briefed", "Assigned")
    url = f"/api/jobs/{data['job']}"
    # Only for the core status it's a stage of.
    refused = client.patch(url, headers=boss(auth), json={"custom_status_id": waiting["id"]})
    assert refused.status_code == 409 and "stage of Paused" in refused.get_json()["error"]
    set_ = client.patch(url, headers=mech(auth), json={"custom_status_id": briefed["id"]})
    assert set_.status_code == 200, set_.get_json()
    assert set_.get_json()["job"]["custom_status"] == {"id": briefed["id"], "name": "Briefed", "core_status": "Assigned"}
    # The core status moving on clears it; the state machine is unchanged.
    client.patch(url, headers=mech(auth), json={"status": "In Progress"})
    client.patch(url, headers=mech(auth), json={"status": "Paused"})
    job = db.session.get(Job, data["job"])
    assert job.status == "Paused" and job.custom_status_id is None
    assert client.patch(url, headers=mech(auth), json={"custom_status_id": waiting["id"]}).status_code == 200
    history = client.get(url, headers=boss(auth)).get_json()["job"]["history"]
    assert history[-1]["action"] == "custom_status" and history[-1]["note"] == "Waiting for parts"
    # Reports still count the core status.
    assert client.get("/api/reports", headers=boss(auth)).get_json()["jobs"]["in_progress"] == 1


def test_statuses_are_checked(client, auth, data, business):
    url = "/api/custom/statuses"
    assert client.post(url, headers=boss(auth), json={"name": "Paused", "core_status": "Paused"}).status_code == 409
    assert client.post(url, headers=boss(auth), json={"name": "Shipped", "core_status": "Completed"}).status_code == 400
    assert client.post(url, headers=boss(auth), json={"name": "X", "core_status": "Nowhere"}).status_code == 400
    other = CustomStatus(company_id=data["other"], name="Theirs", core_status="Assigned")
    db.session.add(other)
    db.session.commit()
    assert client.patch(f"/api/jobs/{data['job']}", headers=boss(auth), json={"custom_status_id": other.id}).status_code == 404
    assert client.patch(f"/api/custom/statuses/{other.id}", headers=boss(auth), json={"name": "Mine"}).status_code == 404


def test_switching_a_status_off_takes_it_off_jobs(client, auth, data, business):
    briefed = add_status(client, auth, "Briefed", "Assigned")
    client.patch(f"/api/jobs/{data['job']}", headers=boss(auth), json={"custom_status_id": briefed["id"]})
    client.patch(f"/api/custom/statuses/{briefed['id']}", headers=boss(auth), json={"active": False})
    assert db.session.get(Job, data["job"]).custom_status_id is None


def test_completing_still_works_with_custom_fields(client, auth, data, business):
    add_field(client, auth, entity="job", label="PO number")
    client.patch(f"/api/jobs/{data['job']}", headers=mech(auth), json={"status": "In Progress"})
    entry = client.get(f"/api/jobs/{data['job']}", headers=mech(auth)).get_json()["job"]["entries"][0]
    client.patch(f"/api/jobs/{data['job']}/entries/{entry['id']}", headers=mech(auth), json={"work_done": "Done"})
    assert client.patch(f"/api/jobs/{data['job']}", headers=mech(auth), json={"status": "Completed", **SIGNED}).status_code == 200
    assert CustomField.query.count() == 1


def test_the_usual_stages_can_be_added_once(client, auth, data):
    headers = auth("boss@acme.test")
    first = client.post("/api/custom/statuses/usual", headers=headers)
    assert first.status_code == 200
    names = {(row["name"], row["core_status"]) for row in first.get_json()["statuses"]}
    assert {("Pending approval", "Pending"), ("Waiting for customer", "Paused"), ("Waiting for external service", "Paused")} <= names
    again = client.post("/api/custom/statuses/usual", headers=headers).get_json()["statuses"]
    assert len(again) == len(first.get_json()["statuses"])
    assert client.post("/api/custom/statuses/usual", headers=auth("mech@acme.test")).status_code == 403
