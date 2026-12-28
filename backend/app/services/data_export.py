"""'Export my data': everything a company has in MechanicPro, as a ZIP.

- One CSV per kind of record (opens in Excel or Google Sheets), and data.json with all of it.
- files.csv lists every photo, video and signature with a download link that works for 7 days.
  The files themselves aren't in the ZIP: a company can have up to 100 GB, too much to zip in
  one web request.
- Password hashes, 2FA secrets and backup codes are never exported.
"""
import csv
import io
import json
import zipfile
from datetime import date, datetime
from decimal import Decimal

from flask import current_app
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app import db
from app.models import (
    AiUsage,
    ApiKey,
    AuditEvent,
    WebhookEndpoint,
    Branch,
    AutomationRule,
    AutomationRun,
    ChecklistTemplate,
    ChecklistTemplateItem,
    Company,
    Customer,
    CustomField,
    CustomStatus,
    CustomerMessage,
    FormSubmission,
    FormTemplate,
    FormVersion,
    Invitation,
    Invoice,
    InvoicePayment,
    Job,
    JobChecklistItem,
    Downtime,
    EquipmentNote,
    FailureCode,
    FeedbackRequest,
    JobCrewMember,
    JobEvent,
    JobFile,
    JobPart,
    LocationPoint,
    Machine,
    MaintenancePlan,
    Meter,
    MeterReading,
    MpesaRequest,
    Payment,
    Quote,
    Review,
    ServiceRecord,
    ServiceRequest,
    ServiceTemplate,
    SmsMessage,
    TechnicianSkill,
    Shift,
    Site,
    Subscription,
    TimeOff,
    User,
    WorkEntry,
)
from app.utils.time import utcnow

LINK_DAYS = 7
# Never leave the server, whatever table they're in.
# The payment token can charge the saved card (with the provider key), so it stays out too.
SECRET_COLUMNS = {
    "password_hash",
    "totp_secret",
    "totp_last_step",
    "code",
    "code_hash",
    "token_hash",
    "payment_token",
    # API keys, webhook signing secrets and calendar links.
    "key_hash",
    "secret",
    "calendar_token_hash",
}


def _rows(model, query):
    columns = [column.name for column in model.__table__.columns if column.name not in SECRET_COLUMNS]
    return columns, [{name: getattr(row, name) for name in columns} for row in query.all()]


def _tables(company_id):
    jobs = db.session.query(Job.id).filter(Job.company_id == company_id)
    templates = db.session.query(ChecklistTemplate.id).filter(ChecklistTemplate.company_id == company_id)
    return {
        "company": (Company, Company.query.filter_by(id=company_id)),
        "branches": (Branch, Branch.query.filter_by(company_id=company_id)),
        "people": (User, User.query.filter_by(company_id=company_id)),
        "skills": (TechnicianSkill, TechnicianSkill.query.filter_by(company_id=company_id)),
        "customers": (Customer, Customer.query.filter_by(company_id=company_id)),
        "equipment": (Machine, Machine.query.filter_by(company_id=company_id)),
        "sites": (Site, Site.query.filter_by(company_id=company_id)),
        "maintenance_plans": (MaintenancePlan, MaintenancePlan.query.filter_by(company_id=company_id)),
        "meters": (Meter, Meter.query.filter_by(company_id=company_id)),
        "meter_readings": (MeterReading, MeterReading.query.filter_by(company_id=company_id)),
        "downtime": (Downtime, Downtime.query.filter_by(company_id=company_id)),
        "failure_codes": (FailureCode, FailureCode.query.filter_by(company_id=company_id)),
        "jobs": (Job, Job.query.filter_by(company_id=company_id)),
        "custom_fields": (CustomField, CustomField.query.filter_by(company_id=company_id)),
        "custom_statuses": (CustomStatus, CustomStatus.query.filter_by(company_id=company_id)),
        "job_history": (JobEvent, JobEvent.query.filter(JobEvent.job_id.in_(jobs))),
        "job_crews": (JobCrewMember, JobCrewMember.query.filter(JobCrewMember.job_id.in_(jobs))),
        "equipment_notes": (EquipmentNote, EquipmentNote.query.filter_by(company_id=company_id)),
        "time_entries": (WorkEntry, WorkEntry.query.filter(WorkEntry.job_id.in_(jobs))),
        "parts_used": (JobPart, JobPart.query.filter(JobPart.job_id.in_(jobs))),
        "job_checklists": (JobChecklistItem, JobChecklistItem.query.filter(JobChecklistItem.job_id.in_(jobs))),
        "checklist_templates": (ChecklistTemplate, ChecklistTemplate.query.filter_by(company_id=company_id)),
        "checklist_template_items": (ChecklistTemplateItem, ChecklistTemplateItem.query.filter(ChecklistTemplateItem.template_id.in_(templates))),
        "services": (ServiceTemplate, ServiceTemplate.query.filter_by(company_id=company_id)),
        "forms": (FormTemplate, FormTemplate.query.filter_by(company_id=company_id)),
        "form_versions": (FormVersion, FormVersion.query.filter(FormVersion.form_id.in_(db.session.query(FormTemplate.id).filter(FormTemplate.company_id == company_id)))),
        "form_answers": (FormSubmission, FormSubmission.query.filter_by(company_id=company_id)),
        "service_records": (ServiceRecord, ServiceRecord.query.filter_by(company_id=company_id)),
        "service_requests": (ServiceRequest, ServiceRequest.query.filter_by(company_id=company_id)),
        "customer_messages": (CustomerMessage, CustomerMessage.query.filter_by(company_id=company_id)),
        "quotations": (Quote, Quote.query.filter_by(company_id=company_id)),
        "invoices": (Invoice, Invoice.query.filter_by(company_id=company_id)),
        "invoice_payments": (InvoicePayment, InvoicePayment.query.filter_by(company_id=company_id)),
        "mpesa_requests": (MpesaRequest, MpesaRequest.query.filter_by(company_id=company_id)),
        "assistant_answers": (AiUsage, AiUsage.query.filter_by(company_id=company_id)),
        "reviews": (Review, Review.query.filter_by(company_id=company_id)),
        "api_keys": (ApiKey, ApiKey.query.filter_by(company_id=company_id)),
        "webhooks": (WebhookEndpoint, WebhookEndpoint.query.filter_by(company_id=company_id)),
        "text_messages": (SmsMessage, SmsMessage.query.filter_by(company_id=company_id)),
        "automation_rules": (AutomationRule, AutomationRule.query.filter_by(company_id=company_id)),
        "automation_log": (AutomationRun, AutomationRun.query.filter_by(company_id=company_id)),
        "feedback_requests": (FeedbackRequest, FeedbackRequest.query.filter_by(company_id=company_id)),
        "time_off": (TimeOff, TimeOff.query.filter_by(company_id=company_id)),
        "shifts": (Shift, Shift.query.filter_by(company_id=company_id)),
        "locations": (LocationPoint, LocationPoint.query.filter_by(company_id=company_id)),
        "invitations": (Invitation, Invitation.query.filter_by(company_id=company_id)),
        "subscriptions": (Subscription, Subscription.query.filter_by(company_id=company_id)),
        "payments": (Payment, Payment.query.filter_by(company_id=company_id)),
        "activity_log": (AuditEvent, AuditEvent.query.filter_by(company_id=company_id)),
        "files": (JobFile, JobFile.query.filter_by(company_id=company_id, status="ready")),
    }


def _plain(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    # Quantities like 1.50: written exactly as stored, not rounded through a float.
    if isinstance(value, Decimal):
        return str(value)
    # Custom fields' values ({field id: value}): written as JSON.
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return value


# Text starting with one of these runs as a formula when the CSV is opened in Excel or Google
# Sheets ("=HYPERLINK(...)" typed as a job title, say).
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def cell(value):
    """A value as a spreadsheet cell: a list of names (a service's skills) as "Electrical;
    Welding", anything else structured (a form's questions or answers) as JSON. Text that would
    start a formula gets a leading apostrophe, so it stays text."""
    if isinstance(value, list) and all(isinstance(item, (str, int, float)) for item in value):
        value = "; ".join(map(str, value))
    elif isinstance(value, (list, dict)):
        value = json.dumps(value, ensure_ascii=False)
    if isinstance(value, str) and value.startswith(FORMULA_START):
        return "'" + value
    return value


def _serializer():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="export-file")


def file_link(record):
    token = _serializer().dumps({"f": record.id, "c": record.company_id})
    return f"{current_app.config['APP_URL'].rstrip('/')}/api/files/export/{token}"


def file_for_link(token):
    try:
        data = _serializer().loads(token, max_age=LINK_DAYS * 86400)
    except (BadSignature, SignatureExpired):
        return None
    if not isinstance(data, dict):
        return None
    return JobFile.query.filter_by(id=data.get("f"), company_id=data.get("c"), status="ready").first()


def build_export(company_id):
    """The ZIP's bytes and its file name."""
    company = db.session.get(Company, company_id)
    everything = {}
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zipped:
        for name, (model, query) in _tables(company_id).items():
            columns, rows = _rows(model, query)
            if name == "files":
                columns = [*columns, "download_link"]
                records = {record.id: record for record in query}
                for row in rows:
                    row["download_link"] = file_link(records[row["id"]])
            everything[name] = [{key: _plain(value) for key, value in row.items()} for row in rows]
            text = io.StringIO()
            writer = csv.DictWriter(text, fieldnames=columns)
            writer.writeheader()
            for row in everything[name]:
                writer.writerow({key: cell(value) for key, value in row.items()})
            # The byte order mark makes Excel read the file as UTF-8 (names like "Wanjirū").
            zipped.writestr(f"{name}.csv", "﻿" + text.getvalue())
        zipped.writestr(
            "data.json",
            json.dumps({"exported_at": utcnow().isoformat(), "company": company.name, "tables": everything}, ensure_ascii=False, indent=1),
        )
        zipped.writestr(
            "README.txt",
            "MechanicPro data export\n\n"
            "Each .csv file is one kind of record; data.json has all of them.\n"
            f"files.csv lists every photo, video and signature. Their download links work for {LINK_DAYS} days.\n"
            "Times are in UTC.\n",
        )
    stamp = utcnow().strftime("%Y-%m-%d")
    safe = "".join(char if char.isalnum() else "-" for char in company.name).strip("-")[:40] or "company"
    return archive.getvalue(), f"mechanicpro-{safe}-{stamp}.zip"
