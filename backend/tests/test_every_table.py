"""Every table belongs somewhere: deleting a company empties it, and the export has it or says why not.

One row goes into each table the app has, so a table added later is covered without touching this file.
"""
from datetime import date, datetime

import pytest
from sqlalchemy import func, select

from app import db
from app.models import Customer, Job, TimeOff
from app.services.company_data import delete_company
from app.services.data_export import _tables, build_export

# Not about a company: sign-in attempts are counted by address, and cleared daily.
NOBODYS = {"auth_attempt"}
SAMPLES = {str: "x", int: 1, float: 1.0, bool: False, datetime: datetime(2026, 1, 5, 9), date: date(2026, 1, 5), dict: {}, list: []}


def a_row(columns, linked):
    """Values for a new row: linked(column) for what points at another table, a sample for what must be filled in."""
    row = {}
    for column in columns:
        if column.foreign_keys:
            row[column.name] = linked(column)
        elif not (column.primary_key or column.nullable or column.default or column.server_default):
            row[column.name] = SAMPLES.get(column.type.python_type, 1)
    return row


def a_row_in_every_table():
    ids = {}
    for table in db.metadata.sorted_tables:
        row = a_row(table.columns, lambda column: ids.get(next(iter(column.foreign_keys)).column.table.name))
        ids[table.name] = db.session.execute(table.insert().values(row)).inserted_primary_key[0]
    db.session.commit()
    return ids


def rows_left():
    return {table.name for table in db.metadata.sorted_tables if db.session.scalar(select(func.count()).select_from(table))}


def test_deleting_a_company_leaves_nothing(app):
    ids = a_row_in_every_table()
    assert rows_left() == set(db.metadata.tables)
    delete_company(ids["company"])
    db.session.commit()
    assert rows_left() == NOBODYS


# Left out of the export on purpose: sign-in secrets, and copies of what is already in it.
NOT_EXPORTED = NOBODYS | {
    "backup_code", "password_reset", "trusted_device", "push_subscription", "mpesa_setting",  # secrets
    "notification", "client_request", "webhook_delivery", "billing_event",  # copies
}


def test_the_export_has_every_table_or_says_why_not(app):
    company = a_row_in_every_table()["company"]
    tables = _tables(company)
    assert {model.__tablename__ for model, _ in tables.values()} == set(db.metadata.tables) - NOT_EXPORTED
    assert [name for name, (_, query) in tables.items() if query.count() != 1] == ["files"]  # still uploading
    build_export(company)


@pytest.mark.parametrize("table, status", [("quote", 409), ("invoice", 409), ("sms_message", 200), ("invitation", 200)])
def test_a_customer_with_only_paperwork(client, auth, data, table, status):
    customer = Customer(company_id=data["acme"], name="Only paperwork", email="paper@only.test")
    db.session.add(customer)
    db.session.flush()
    values = {"company_id": data["acme"], "customer_id": customer.id}
    table = db.metadata.tables[table]
    db.session.execute(table.insert().values(a_row(table.columns, lambda column: values.get(column.name))))
    db.session.commit()
    assert client.delete(f"/api/customers/{customer.id}", headers=auth("boss@acme.test")).status_code == status


def test_days_away_go_with_the_person(client, auth, data):
    db.session.add(TimeOff(company_id=data["acme"], user_id=data["mechanic"], start_on=date(2026, 1, 5), end_on=date(2026, 1, 6), reason="Sick"))
    Job.query.filter_by(mechanic_id=data["mechanic"]).update({"status": "Completed"})
    db.session.commit()
    assert client.delete(f"/api/users/{data['mechanic']}", headers=auth("boss@acme.test")).status_code == 200
    assert TimeOff.query.count() == 0
