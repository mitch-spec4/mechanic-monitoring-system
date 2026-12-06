from app import db
from app.models.invoicing import Invoice, Quote
from app.models.user import User
from tests.conftest import PASSWORD, login

LINES = [{"description": "Service", "quantity": "1", "unit_cents": 100000}]


def join_as_contact(client, auth, data, email="second@acme.test"):
    """A second person for the same customer: invited with customer_id, then accepted."""
    sent = client.post("/api/customers/invite", json={"name": "Second Contact", "email": email, "role": "customer", "customer_id": data["acme_customer"]}, headers=auth("boss@acme.test"))
    assert sent.status_code == 201, sent.get_json()
    done = client.post("/api/auth/accept-invitation", json={"code": sent.get_json()["code"], "name": "Second Contact", "email": email, "password": PASSWORD, "accept_terms": True})
    assert done.status_code == 201, done.get_json()
    return User.query.filter_by(email=email).one()


def bill(data, status="Sent"):
    quote = Quote(company_id=data["acme"], customer_id=data["acme_customer"], number="QUO-1", status=status, lines=LINES)
    invoice = Invoice(company_id=data["acme"], customer_id=data["acme_customer"], number="INV-1", status="Issued", lines=LINES)
    db.session.add_all([quote, invoice])
    db.session.commit()
    return quote.id, invoice.id


def test_a_customer_can_have_several_people_who_share_its_records(client, auth, data):
    second = join_as_contact(client, auth, data)
    assert second.customer_id == data["acme_customer"]
    contacts = client.get(f"/api/customers/{data['acme_customer']}/contacts", headers=auth("boss@acme.test")).get_json()["contacts"]
    assert {c["email"] for c in contacts} == {"cust@acme.test", "second@acme.test"}
    assert all(c["permissions"] == {"billing": True, "approve": True, "request": True} for c in contacts)
    mine = client.get("/api/machines", headers=auth("second@acme.test")).get_json()["machines"]
    assert [m["id"] for m in mine] == [data["machine"]]
    # Only for customers the company has, and only for customers.
    assert client.post("/api/customers/invite", json={"name": "X", "email": "x@x.test", "role": "customer", "customer_id": data["other_customer"]}, headers=auth("boss@acme.test")).status_code == 404
    assert client.post("/api/customers/invite", json={"name": "X", "email": "y@x.test", "role": "mechanic", "customer_id": data["acme_customer"]}, headers=auth("boss@acme.test")).status_code == 400


def test_permissions_limit_what_one_contact_can_do_and_not_the_other(client, auth, data):
    quote_id, invoice_id = bill(data)
    second = join_as_contact(client, auth, data)
    boss, theirs, first = auth("boss@acme.test"), auth("second@acme.test"), auth("cust@acme.test")
    url = f"/api/customers/contacts/{second.id}/permissions"
    # Not seeing billing: nothing about quotes and invoices, in any form.
    assert client.put(url, json={"billing": False}, headers=boss).status_code == 200
    for path in ("/api/invoicing/invoices", "/api/invoicing/quotes", f"/api/invoicing/invoices/{invoice_id}", f"/api/invoicing/invoices/{invoice_id}/pdf", f"/api/invoicing/quotes/{quote_id}/pdf"):
        assert client.get(path, headers=theirs).status_code == 403, path
    assert client.post(f"/api/mpesa/invoices/{invoice_id}/pay", json={"phone": "0712345678", "amount": 10}, headers=theirs).status_code == 403
    assert client.get("/api/invoicing/invoices", headers=first).status_code == 200  # the other contact is untouched
    # Billing but not approving.
    client.put(url, json={"billing": True, "approve": False}, headers=boss)
    assert client.get("/api/invoicing/invoices", headers=theirs).status_code == 200
    assert client.post(f"/api/invoicing/quotes/{quote_id}/decision", json={"decision": "approve", "name": "S"}, headers=theirs).status_code == 403
    assert client.post(f"/api/invoicing/quotes/{quote_id}/decision", json={"decision": "approve", "name": "F"}, headers=first).status_code == 200
    # Not asking for service.
    client.put(url, json={"request": False}, headers=boss)
    assert client.post("/api/customers/requests", json={"subject": "Leak", "description": "x"}, headers=theirs).status_code == 403
    assert db.session.get(User, second.id).customer_permissions == {"billing": True, "approve": False, "request": False}


def test_only_the_companys_managers_can_change_permissions(client, auth, data):
    second = join_as_contact(client, auth, data)
    url = f"/api/customers/contacts/{second.id}/permissions"
    for who in ("cust@acme.test", "second@acme.test", "mech@acme.test", "boss@other.test"):
        assert client.put(url, json={"billing": False}, headers=auth(who)).status_code in (403, 404), who
    assert client.put(url, json={"billing": "no"}, headers=auth("boss@acme.test")).status_code == 400
    assert client.get(f"/api/customers/{data['acme_customer']}/contacts", headers=auth("boss@other.test")).status_code == 404
