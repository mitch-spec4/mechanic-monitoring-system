from datetime import timedelta

import pytest

from app import db
from app.models.customer import Customer
from app.models.invoicing import Invoice
from app.models import Company
from app.services.equipment import company_today
from app.utils.time import utcnow

LINES = [{"description": "Call-out", "quantity": "1", "unit_price": "2000"}, {"description": "Labour", "quantity": "2.5", "unit_price": "1500.50"}]
# 2000 + 3751.25 = 5751.25


def make_quote(client, headers, data, **extra):
    body = {"customer_id": data["acme_customer"], "lines": LINES, **extra}
    response = client.post("/api/invoicing/quotes", json=body, headers=headers)
    assert response.status_code == 201, response.get_json()
    return response.get_json()["quote"]


def make_issued_invoice(client, headers, data, **extra):
    body = {"customer_id": data["acme_customer"], "lines": LINES, **extra}
    invoice = client.post("/api/invoicing/invoices", json=body, headers=headers).get_json()["invoice"]
    return client.post(f"/api/invoicing/invoices/{invoice['id']}/issue", headers=headers).get_json()["invoice"]


def test_sums_round_to_the_cent_with_discount_then_tax(client, auth, data):
    boss = auth("boss@acme.test")
    assert client.patch("/api/invoicing/settings", json={"tax_percent": "16", "tax_label": "VAT"}, headers=boss).status_code == 200
    quote = make_quote(client, boss, data, discount="751.25")
    assert quote["subtotal_cents"] == 575125
    assert quote["discount_cents"] == 75125
    assert quote["tax_cents"] == 80000  # 16% of 5000.00
    assert quote["total_cents"] == 580000
    assert quote["tax_label"] == "VAT"
    # A later change of the rate doesn't move a quote that exists.
    client.patch("/api/invoicing/settings", json={"tax_percent": "0"}, headers=boss)
    assert client.get(f"/api/invoicing/quotes/{quote['id']}", headers=boss).get_json()["quote"]["tax_cents"] == 80000


def test_bad_lines_and_amounts_are_refused(client, auth, data):
    boss = auth("boss@acme.test")
    base = {"customer_id": data["acme_customer"]}
    for lines in ([], "x", [{"description": "", "quantity": "1", "unit_price": "5"}], [{"description": "a", "quantity": "0", "unit_price": "5"}],
                  [{"description": "a", "quantity": "1.234", "unit_price": "5"}], [{"description": "a", "quantity": "1", "unit_price": "-5"}],
                  [{"description": "a", "quantity": "1", "unit_price": "abc"}]):
        assert client.post("/api/invoicing/quotes", json={**base, "lines": lines}, headers=boss).status_code == 400, lines
    too_big = client.post("/api/invoicing/quotes", json={**base, "lines": LINES, "discount": "99999"}, headers=boss)
    assert too_big.status_code == 400


def test_a_quote_goes_draft_sent_approved_and_becomes_one_invoice(client, auth, data):
    boss, customer = auth("boss@acme.test"), auth("cust@acme.test")
    quote = make_quote(client, boss, data)
    assert quote["number"] == "QUO-0001" and quote["status"] == "Draft"
    # The customer can't see a draft or write one.
    assert client.get(f"/api/invoicing/quotes/{quote['id']}", headers=customer).status_code == 404
    assert client.get("/api/invoicing/quotes", headers=customer).get_json()["quotes"] == []
    assert client.post("/api/invoicing/quotes", json={"customer_id": data["acme_customer"], "lines": LINES}, headers=customer).status_code == 403
    assert client.post(f"/api/invoicing/quotes/{quote['id']}/send", headers=boss).status_code == 200
    assert client.patch(f"/api/invoicing/quotes/{quote['id']}", json={"terms": "x"}, headers=boss).status_code == 409
    assert [q["id"] for q in client.get("/api/invoicing/quotes", headers=customer).get_json()["quotes"]] == [quote["id"]]
    # No invoice before approval.
    assert client.post(f"/api/invoicing/quotes/{quote['id']}/invoice", headers=boss).status_code == 409
    answer = client.post(f"/api/invoicing/quotes/{quote['id']}/decision", json={"decision": "approve", "name": "Jane Customer"}, headers=customer)
    assert answer.status_code == 200 and answer.get_json()["quote"]["status"] == "Approved"
    assert answer.get_json()["quote"]["decided_by"] == "Jane Customer"
    assert client.post(f"/api/invoicing/quotes/{quote['id']}/decision", json={"decision": "reject", "name": "Jane"}, headers=customer).status_code == 409
    invoice = client.post(f"/api/invoicing/quotes/{quote['id']}/invoice", headers=boss)
    assert invoice.status_code == 201 and invoice.get_json()["invoice"]["total_cents"] == 575125
    assert client.post(f"/api/invoicing/quotes/{quote['id']}/invoice", headers=boss).status_code == 409


def test_an_expired_quote_cannot_be_answered(client, auth, data):
    boss, customer = auth("boss@acme.test"), auth("cust@acme.test")
    yesterday = (utcnow().date() - timedelta(days=1)).isoformat()
    quote = make_quote(client, boss, data, valid_until=yesterday)
    client.post(f"/api/invoicing/quotes/{quote['id']}/send", headers=boss)
    assert client.get(f"/api/invoicing/quotes/{quote['id']}", headers=customer).get_json()["quote"]["display_status"] == "Expired"
    assert client.post(f"/api/invoicing/quotes/{quote['id']}/decision", json={"decision": "approve", "name": "J"}, headers=customer).status_code == 410


def test_invoice_numbers_come_when_issued_and_never_repeat(client, auth, data):
    boss = auth("boss@acme.test")
    draft = client.post("/api/invoicing/invoices", json={"customer_id": data["acme_customer"], "lines": LINES}, headers=boss).get_json()["invoice"]
    assert draft["number"] is None and draft["status"] == "Draft"
    first = make_issued_invoice(client, boss, data)
    second = make_issued_invoice(client, boss, data)
    assert (first["number"], second["number"]) == ("INV-0001", "INV-0002")
    # An issued invoice is final.
    assert client.patch(f"/api/invoicing/invoices/{first['id']}", json={"terms": "x"}, headers=boss).status_code == 409
    assert client.delete(f"/api/invoicing/invoices/{first['id']}", headers=boss).status_code == 409


def test_payments_add_up_and_cannot_overpay_or_repeat(client, auth, data):
    boss = auth("boss@acme.test")
    invoice = make_issued_invoice(client, boss, data)
    url = f"/api/invoicing/invoices/{invoice['id']}/payments"
    assert invoice["balance_cents"] == 575125 and invoice["payment_status"] == "Unpaid"
    part = client.post(url, json={"amount": "1000", "method": "M-Pesa", "reference": "QWE123"}, headers=boss)
    assert part.status_code == 201
    paid = part.get_json()["invoice"]
    assert (paid["paid_cents"], paid["payment_status"], paid["balance_cents"]) == (100000, "Partly paid", 475125)
    assert client.post(url, json={"amount": "1000", "method": "M-Pesa", "reference": "QWE123"}, headers=boss).status_code == 409
    assert client.post(url, json={"amount": "5000", "method": "Cash"}, headers=boss).status_code == 409  # more than owed
    assert client.post(url, json={"amount": "10", "method": "Barter"}, headers=boss).status_code == 400
    assert client.post(url, json={"amount": "0", "method": "Cash"}, headers=boss).status_code == 400
    tomorrow = (company_today(db.session.get(Company, data["acme"])) + timedelta(days=1)).isoformat()
    assert client.post(url, json={"amount": "10", "method": "Cash", "paid_on": tomorrow}, headers=boss).status_code == 400
    done = client.post(url, json={"amount": "4751.25", "method": "Bank transfer"}, headers=boss).get_json()["invoice"]
    assert (done["payment_status"], done["balance_cents"]) == ("Paid", 0)
    assert client.post(url, json={"amount": "1", "method": "Cash"}, headers=boss).status_code == 409


def test_payments_are_never_edited_only_reversed(client, auth, data):
    boss = auth("boss@acme.test")
    invoice = make_issued_invoice(client, boss, data)
    payment = client.post(f"/api/invoicing/invoices/{invoice['id']}/payments", json={"amount": "500", "method": "Cash"}, headers=boss).get_json()["invoice"]["payments"][0]
    # Can't void while money is on it.
    assert client.post(f"/api/invoicing/invoices/{invoice['id']}/void", json={"reason": "wrong"}, headers=boss).status_code == 409
    assert client.post(f"/api/invoicing/payments/{payment['id']}/reverse", json={}, headers=boss).status_code == 400  # a reason is needed
    back = client.post(f"/api/invoicing/payments/{payment['id']}/reverse", json={"reason": "Typed twice"}, headers=boss)
    assert back.status_code == 200 and back.get_json()["invoice"]["paid_cents"] == 0
    assert [p["kind"] for p in back.get_json()["invoice"]["payments"]] == ["payment", "reversal"]
    assert client.post(f"/api/invoicing/payments/{payment['id']}/reverse", json={"reason": "again"}, headers=boss).status_code == 409
    voided = client.post(f"/api/invoicing/invoices/{invoice['id']}/void", json={"reason": "Wrong customer"}, headers=boss)
    assert voided.status_code == 200 and voided.get_json()["invoice"]["payment_status"] == "Void"
    assert client.post(f"/api/invoicing/invoices/{invoice['id']}/payments", json={"amount": "1", "method": "Cash"}, headers=boss).status_code == 409


def test_overdue_is_worked_out_from_the_due_date(client, auth, data):
    boss = auth("boss@acme.test")
    late = (utcnow().date() - timedelta(days=3)).isoformat()
    invoice = make_issued_invoice(client, boss, data, due_on=late)
    assert invoice["payment_status"] == "Overdue"


def test_customers_see_only_their_own_issued_documents(client, auth, data):
    boss, customer = auth("boss@acme.test"), auth("cust@acme.test")
    mine = make_issued_invoice(client, boss, data)
    draft = client.post("/api/invoicing/invoices", json={"customer_id": data["acme_customer"], "lines": LINES}, headers=boss).get_json()["invoice"]
    other_customer = Customer(name="Second Customer", email="second@acme.test", company_id=data["acme"])
    db.session.add(other_customer)
    db.session.commit()
    theirs = make_issued_invoice(client, boss, data | {"acme_customer": other_customer.id})
    listed = [i["id"] for i in client.get("/api/invoicing/invoices", headers=customer).get_json()["invoices"]]
    assert listed == [mine["id"]]
    for hidden in (draft["id"], theirs["id"]):
        assert client.get(f"/api/invoicing/invoices/{hidden}", headers=customer).status_code == 404
        assert client.get(f"/api/invoicing/invoices/{hidden}/pdf", headers=customer).status_code == 404
    # The customer can't act as the company.
    assert client.post(f"/api/invoicing/invoices/{mine['id']}/payments", json={"amount": "1", "method": "Cash"}, headers=customer).status_code == 403
    assert client.post(f"/api/invoicing/invoices/{mine['id']}/void", json={"reason": "x"}, headers=customer).status_code == 403


def test_another_company_cannot_touch_these_documents(client, auth, data):
    boss, other = auth("boss@acme.test"), auth("boss@other.test")
    quote = make_quote(client, boss, data)
    invoice = make_issued_invoice(client, boss, data)
    payment = client.post(f"/api/invoicing/invoices/{invoice['id']}/payments", json={"amount": "10", "method": "Cash"}, headers=boss).get_json()["invoice"]["payments"][0]
    for method, url in (
        ("get", f"/api/invoicing/quotes/{quote['id']}"), ("get", f"/api/invoicing/quotes/{quote['id']}/pdf"), ("post", f"/api/invoicing/quotes/{quote['id']}/send"),
        ("get", f"/api/invoicing/invoices/{invoice['id']}"), ("get", f"/api/invoicing/invoices/{invoice['id']}/pdf"), ("post", f"/api/invoicing/invoices/{invoice['id']}/void"),
        ("post", f"/api/invoicing/invoices/{invoice['id']}/payments"), ("post", f"/api/invoicing/payments/{payment['id']}/reverse"), ("get", f"/api/invoicing/payments/{payment['id']}/receipt"),
    ):
        assert getattr(client, method)(url, json={"amount": "1", "method": "Cash", "reason": "x"} if method == "post" else None, headers=other).status_code == 404, url
    assert client.get("/api/invoicing/invoices", headers=other).get_json()["invoices"] == []
    # And can't invoice someone else's customer.
    assert client.post("/api/invoicing/invoices", json={"customer_id": data["acme_customer"], "lines": LINES}, headers=other).status_code == 404


@pytest.mark.parametrize("path", ["quotes/{q}/pdf", "invoices/{i}/pdf", "payments/{p}/receipt"])
def test_documents_come_out_as_pdf_for_both_sides(client, auth, data, path):
    boss, customer = auth("boss@acme.test"), auth("cust@acme.test")
    quote = make_quote(client, boss, data)
    client.post(f"/api/invoicing/quotes/{quote['id']}/send", headers=boss)
    invoice = make_issued_invoice(client, boss, data)
    payment = client.post(f"/api/invoicing/invoices/{invoice['id']}/payments", json={"amount": "10", "method": "Cash"}, headers=boss).get_json()["invoice"]["payments"][0]
    url = "/api/invoicing/" + path.format(q=quote["id"], i=invoice["id"], p=payment["id"])
    for who in (boss, customer):
        response = client.get(url, headers=who)
        assert response.status_code == 200 and response.data.startswith(b"%PDF") and response.mimetype == "application/pdf"


def test_the_activity_log_notes_money_events_and_customers_are_told(client, auth, data):
    from app.models.notification import Notification
    from app.models.security import AuditEvent

    boss = auth("boss@acme.test")
    invoice = make_issued_invoice(client, boss, data)
    client.post(f"/api/invoicing/invoices/{invoice['id']}/payments", json={"amount": "10", "method": "Cash"}, headers=boss)
    actions = {event.action for event in AuditEvent.query.filter_by(company_id=data["acme"]).all()}
    assert {"invoice_issued", "payment_recorded"} <= actions
    titles = [n.title for n in Notification.query.filter_by(user_id=data["customer"]).all()]
    assert "New invoice" in titles and "Payment received" in titles
    assert Invoice.query.filter_by(company_id=data["acme"]).count() == 1


def test_the_dashboard_counts_billing_collected_owed_and_quote_answers(client, auth, data):
    boss, customer = auth("boss@acme.test"), auth("cust@acme.test")
    today = company_today(db.session.get(Company, data["acme"]))
    late = (today - timedelta(days=2)).isoformat()
    first = make_issued_invoice(client, boss, data, due_on=late)  # 5,751.25 owed, overdue
    second = make_issued_invoice(client, boss, data)
    client.post(f"/api/invoicing/invoices/{second['id']}/payments", json={"amount": "1000", "method": "Cash"}, headers=boss)
    for decision in ("approve", "reject"):
        quote = make_quote(client, boss, data)
        client.post(f"/api/invoicing/quotes/{quote['id']}/send", headers=boss)
        client.post(f"/api/invoicing/quotes/{quote['id']}/decision", json={"decision": decision, "name": "Jane"}, headers=customer)
    billing = client.get(f"/api/insights?start={today.isoformat()}&end={today.isoformat()}", headers=boss).get_json()["insights"]["billing"]
    assert billing["invoiced_cents"] == 2 * 575125 and billing["collected_cents"] == 100000
    assert billing["outstanding_cents"] == 2 * 575125 - 100000
    assert (billing["overdue_cents"], billing["overdue_count"]) == (575125, 1)
    assert (billing["quotes_answered"], billing["quotes_approved"], billing["quote_approval_percent"]) == (2, 1, 50)
    assert first["number"] and client.get("/api/insights", headers=auth("boss@other.test")).get_json()["insights"]["billing"]["invoiced_cents"] == 0
