"""The demo company, DK Engineering: a Nairobi service business with mechanics, customers, their
sites and machines, maintenance plans, and jobs at every stage, with worksheets, shifts, a
signed-off job, reviews and requests.

It's built in two ways from the same code:
- seed.py loads it once for local development, with a shared password on every account;
- "Try the demo" gives each visitor a private copy. Its accounts have no usable password (the
  button is the only way in), it never sends email, and it is deleted DEMO_HOURS later.
"""
import io
import math
import secrets
from datetime import datetime, time, timedelta

from PIL import Image, ImageDraw

from app import db
from app.models import (
    ChecklistTemplate,
    ChecklistTemplateItem,
    Company,
    Customer,
    CustomerMessage,
    FormSubmission,
    FormTemplate,
    FormVersion,
    Job,
    JobChecklistItem,
    JobEvent,
    JobFile,
    JobPart,
    LocationPoint,
    Machine,
    MaintenancePlan,
    Meter,
    MeterReading,
    Downtime,
    TechnicianSkill,
    Notification,
    Payment,
    Review,
    ServiceRecord,
    ServiceRequest,
    ServiceTemplate,
    Shift,
    Site,
    Subscription,
    User,
    WorkEntry,
)
from app.services.company_data import delete_company, delete_files
from app.services.equipment import site_label
from app.services.plans import CURRENCY, add_period, price_cents
from app.services.storage import storage
from app.services.worksheet import copy_checklist, fill_service_record
from app.utils.time import utcnow
from app.utils.validation import ValidationError
from app.i18n import _

DEMO_HOURS = 24
# A ceiling on demo copies alive at once, so a flood of visitors can't fill the database.
MAX_LIVE_COPIES = 300
# Not a password hash at all, so no password can ever match it.
NO_PASSWORD = "!demo"

CHECKLISTS = {
    "Repair": [("Isolate power and lock out the machine", True), ("Identify and record the fault", True), ("Test run after the repair", True), ("Clean the work area", False)],
    "Inspection": [("Visual inspection for leaks and damage", True), ("Check fluid levels", True), ("Photograph the machine's condition", False)],
    "Preventive maintenance": [("Change oil and filters", True), ("Check belts and hoses", True), ("Update the service sticker", False)],
}

SERVICES = (
    (
        "Generator 500-hour service", "Oil, filters, coolant and belts, a load test, and a check of the batteries and alternator.",
        "Generator", "Preventive maintenance", 180, ("Generators", "Electrical"), "direct",
    ),
    ("Compressor full service", "Oil, air and separator filters, belts, and a leak and pressure test.", "Compressor", "Preventive maintenance", 120, ("Compressors",), "direct"),
    ("Breakdown call-out", "Something has stopped working and you're not sure why.", None, "Repair", 120, (), "inspection"),
    ("Conveyor belt replacement", "Remove the worn belt, fit and align the new one, and test run under load.", "Conveyor", "Repair", 240, ("Conveyors", "Welding"), "none"),
)


FORMS = (
    (
        "Generator load test certificate",
        "Issued after a generator service: levels, a load test, and the result.",
        [
            {"id": "before", "type": "heading", "label": "Before the test"},
            {"id": "levels", "type": "yesno", "label": "Oil and coolant levels correct", "required": True},
            {"id": "hours", "type": "number", "label": "Running hours", "required": True},
            {"id": "test", "type": "heading", "label": "Load test"},
            {"id": "load_test", "type": "yesno", "label": "Load test done", "required": True},
            {"id": "load_kw", "type": "number", "label": "Load applied (kW)", "required": True, "show_if": {"field": "load_test", "equals": "yes"}},
            {"id": "voltage", "type": "number", "label": "Output voltage (V)", "required": True, "show_if": {"field": "load_test", "equals": "yes"}},
            {"id": "no_test", "type": "text", "label": "Why not?", "required": True, "show_if": {"field": "load_test", "equals": "no"}},
            {"id": "result", "type": "choice", "label": "Result", "required": True, "options": ["Pass", "Pass with advice", "Fail"]},
            {"id": "advice", "type": "text", "label": "Advice for the customer", "long": True},
            {"id": "panel", "type": "photo", "label": "Control panel after the test"},
            {"id": "next_due", "type": "date", "label": "Next service due"},
            {"id": "signature", "type": "signature", "label": "Technician's signature", "required": True},
        ],
        ("Generator 500-hour service",),
        True,
        True,
    ),
    (
        "Inspection certificate",
        "The equipment's condition after an inspection.",
        [
            {"id": "condition", "type": "choice", "label": "Overall condition", "required": True, "options": ["Good", "Fair", "Poor"]},
            {"id": "safe", "type": "yesno", "label": "Safe to operate", "required": True},
            {"id": "faults", "type": "yesno", "label": "Faults found", "required": True},
            {"id": "fault_notes", "type": "text", "label": "Describe the faults", "required": True, "long": True, "show_if": {"field": "faults", "equals": "yes"}},
            {"id": "photo", "type": "photo", "label": "Photo of the equipment"},
            {"id": "next_due", "type": "date", "label": "Next inspection due"},
            {"id": "signature", "type": "signature", "label": "Inspector's signature", "required": True},
        ],
        ("Inspection",),
        False,
        True,
    ),
    (
        "Site safety check",
        "Before starting a repair. For the team only.",
        [
            {"id": "isolated", "type": "yesno", "label": "Machine isolated and locked out", "required": True},
            {"id": "area", "type": "yesno", "label": "Work area made safe and signposted", "required": True},
            {"id": "ppe", "type": "choice", "label": "Protective equipment worn", "options": ["Gloves and glasses", "Full PPE", "Not needed"]},
            {"id": "hazards", "type": "text", "label": "Hazards noticed", "long": True},
        ],
        ("Repair",),
        False,
        False,
    ),
)


def populate(company, tag=None, password=None):
    """Fill an empty company with the demo data. Without a tag, accounts get the fixed local
    addresses (james@mechanicpro.test, abc@example.com...); with one, unique addresses for a copy."""
    now = utcnow()
    today = now.date()

    def email(local, domain):
        return f"{local}.{tag}@demo.mechanicpro.test" if tag else f"{local}@{domain}"

    def person(name, address, role, customer=None):
        user = User(name=name, email=address, role=role, company_id=company.id, customer_id=customer.id if customer else None, email_verified_at=now)
        if password:
            user.set_password(password)
        else:
            user.password_hash = NO_PASSWORD
        db.session.add(user)
        db.session.flush()
        return user

    def customer_with_login(name, local, phone):
        customer = Customer(name=name, email=email(local, "example.com"), phone=phone, company_id=company.id)
        db.session.add(customer)
        db.session.flush()
        person(name, customer.email, "customer", customer)
        return customer

    def site(owner, name, address, position):
        record = Site(company_id=company.id, customer_id=owner.id, name=name, address=address, latitude=position[0], longitude=position[1])
        db.session.add(record)
        db.session.flush()
        return record

    def machine(name, model, serial_no, owner, place, kind, maker, installed_years_ago, status="Operational"):
        record = Machine(
            name=name, model=model, serial_no=serial_no, customer_id=owner.id, company_id=company.id, status=status,
            site_id=place.id, equipment_type=kind, manufacturer=maker, installed_on=today - timedelta(days=365 * installed_years_ago),
        )
        db.session.add(record)
        db.session.flush()
        return record

    # The order matters: the first boss, mechanic and customer are the people "Try the demo" signs in as.
    boss = person("James Mwangi", email("james", "mechanicpro.test"), "boss")
    mitch = person("Mitch Kamau", email("mitch", "mechanicpro.test"), "mechanic")
    amina = person("Amina Otieno", email("amina", "mechanicpro.test"), "mechanic")
    brian = person("Brian Kariuki", email("brian", "mechanicpro.test"), "mechanic")
    # What an hour of each technician's time costs, for job costing (KSh, in cents).
    mitch.pay_rate_cents, amina.pay_rate_cents, brian.pay_rate_cents = 60000, 65000, 55000
    # The workshop in Industrial Area: routes start here when a technician hasn't shared where they are.
    company.base_latitude, company.base_longitude = -1.3080, 36.8510
    abc = customer_with_login("ABC Engineering", "abc", "+254 712 345 678")
    kenya = customer_with_login("Kenya Motors", "kenya", "+254 723 456 789")
    xyz = customer_with_login("XYZ Factory", "xyz", "+254 734 567 890")

    abc_plant = site(abc, "Industrial Area plant", "Enterprise Road, Industrial Area", (-1.3105, 36.8470))
    abc_yard = site(abc, "Athi River yard", "Namanga Road, Athi River", (-1.4560, 36.9780))
    kenya_workshop = site(kenya, "Thika Road workshop", "Thika Road, Kasarani", (-1.2190, 36.8880))
    xyz_factory = site(xyz, "Nairobi South factory", "Likoni Road, Nairobi South", (-1.3120, 36.8300))

    generator = machine("Generator G-102", "CAT XQ200", "G102-88421", abc, abc_plant, "Generator", "Caterpillar", 4)
    excavator = machine("Excavator EX-01", "Komatsu PC210", "EX01-55218", abc, abc_yard, "Excavator", "Komatsu", 6, "Under Maintenance")
    compressor = machine("Compressor C-55", "Atlas Copco GA30", "C55-77890", kenya, kenya_workshop, "Compressor", "Atlas Copco", 3)
    pump = machine("Hydraulic Pump H-21", "Parker PVP", "H21-44012", kenya, kenya_workshop, "Pump", "Parker", 5, "Under Repair")
    conveyor = machine("Conveyor Line CL-4", "Dorner 2200", "CL4-99120", xyz, xyz_factory, "Conveyor", "Dorner", 2)
    mixer = machine("Industrial Mixer MX-08", "Hobart H600", "MX08-11987", xyz, xyz_factory, "Mixer", "Hobart", 7)

    # Planned maintenance: the generator's oil change comes due in four days (its job is created by
    # the daily run, or by "Create the job now"); the compressor's half-year service is weeks away.
    db.session.add_all(
        [
            MaintenancePlan(
                company_id=company.id, machine_id=generator.id, title="Oil and filter change", job_type="Preventive maintenance",
                every=3, unit="months", next_due=today + timedelta(days=4), last_done=today - timedelta(days=88),
            ),
            MaintenancePlan(
                company_id=company.id, machine_id=compressor.id, title="Full service", job_type="Preventive maintenance",
                every=6, unit="months", next_due=today + timedelta(days=40), last_done=today - timedelta(days=142),
            ),
        ]
    )

    # The compressor's hour meter, read on the last few visits, with a service every 500 hours.
    # It's at 3,180 of 3,500, so a reading of 3,450 or more brings that service due.
    hours = Meter(company_id=company.id, machine_id=compressor.id, name="Running hours", unit="hours")
    db.session.add(hours)
    db.session.flush()
    for days_ago, value in ((120, 2610), (75, 2840), (30, 3010), (6, 3180)):
        db.session.add(MeterReading(company_id=company.id, meter_id=hours.id, value=value, reading_at=now - timedelta(days=days_ago), recorded_by=amina.id))
    db.session.add(
        MaintenancePlan(
            company_id=company.id, machine_id=compressor.id, title="500-hour service", job_type="Preventive maintenance",
            trigger="reading", meter_id=hours.id, every_reading=500, next_reading=3500,
        )
    )

    # Skills and certificates for smart scheduling: Mitch's electrical certificate runs out in three
    # weeks (a reminder is due), and only Brian welds.
    for person, name, reference, expires in (
        (mitch, "Generators", None, None),
        (mitch, "Electrical", "EPRA class C1", today + timedelta(days=21)),
        (amina, "Compressors", None, None),
        (amina, "Electrical", "EPRA class C1", today + timedelta(days=400)),
        (brian, "Conveyors", None, None),
        (brian, "Welding", "NITA grade II", None),
    ):
        db.session.add(TechnicianSkill(company_id=company.id, user_id=person.id, name=name, reference=reference, expires_on=expires))

    # Downtime for the reliability report: the pump is down now (it's under repair); the conveyor
    # stopped twice in the last two months.
    db.session.add_all(
        [
            Downtime(company_id=company.id, machine_id=pump.id, started_at=now - timedelta(hours=26), note="Losing pressure", recorded_by=mitch.id),
            Downtime(
                company_id=company.id, machine_id=conveyor.id, started_at=now - timedelta(days=50), ended_at=now - timedelta(days=50) + timedelta(hours=5),
                note="Belt snapped", recorded_by=brian.id, ended_by=brian.id,
            ),
            Downtime(
                company_id=company.id, machine_id=conveyor.id, started_at=now - timedelta(days=12), ended_at=now - timedelta(days=12) + timedelta(hours=3),
                note="Motor tripped", recorded_by=brian.id, ended_by=brian.id,
            ),
        ]
    )

    checklists = {}
    for job_type, items in CHECKLISTS.items():
        template = ChecklistTemplate(company_id=company.id, job_type=job_type)
        db.session.add(template)
        db.session.flush()
        checklists[job_type] = template.id
        for position, (label, required) in enumerate(items):
            db.session.add(ChecklistTemplateItem(template_id=template.id, label=label, required=required, position=position))

    # The services DK Engineering offers: customers book the generator and compressor services
    # directly, a breakdown with an inspection first; belt replacements are planned by managers.
    services = {}
    for name, description, kind, checklist, minutes, skills, booking in SERVICES:
        services[name] = ServiceTemplate(
            company_id=company.id, name=name, description=description, equipment_type=kind, checklist_id=checklists.get(checklist),
            duration_minutes=minutes, skills=list(skills), booking=booking,
        )
        db.session.add(services[name])
    db.session.flush()

    def job(title, description, priority, status, due_in_days, customer, record, mechanic, job_type):
        # At its equipment's site, as a new job is unless another place is typed.
        location = site_label(db.session.get(Site, record.site_id))
        created = Job(
            title=title, description=description, priority=priority, job_type=job_type, status=status, location=location,
            due_date=today + timedelta(days=due_in_days), company_id=company.id, customer_id=customer.id,
            machine_id=record.id, mechanic_id=mechanic.id if mechanic else None,
        )
        db.session.add(created)
        db.session.flush()
        return created

    generator_job = job("Service Generator G-102", "Generator overheating after two hours of operation.", "High", "In Progress", 1, abc, generator, mitch, "Preventive maintenance")
    excavator_job = job("Inspect Excavator EX-01", "Hydraulic pressure drops during heavy lifting.", "Urgent", "Assigned", 2, abc, excavator, amina, "Inspection")
    compressor_job = job("Compressor C-55 maintenance", "Complete the scheduled oil change and inspection.", "Medium", "Accepted", 0, kenya, compressor, mitch, "Preventive maintenance")
    pump_job = job("Repair Hydraulic Pump H-21", "Investigate oil leak near the main seal.", "High", "Pending", 7, kenya, pump, None, "Repair")
    conveyor_job = job("Conveyor Line CL-4 inspection", "Routine belt alignment and safety inspection.", "Low", "Completed", -3, xyz, conveyor, brian, "Inspection")
    mixer_job = job("Industrial Mixer MX-08 repair", "Mixer produces abnormal vibration under load.", "High", "Paused", 5, xyz, mixer, brian, "Repair")
    # Mitch's day: the compressor's service (from the catalog, 2 hours) and the generator (about 2½).
    compressor_job.service_id = services["Compressor full service"].id
    compressor_job.estimated_minutes = services["Compressor full service"].duration_minutes
    generator_job.estimated_minutes = 150

    def worksheet(record, entries=(), parts=(), ticked=0, statuses=()):
        """A job's history, time entries, parts and checklist."""
        stamp = now - timedelta(days=4)
        # Created when its history says, so "time to complete" in Insights is real.
        record.created_at = stamp
        db.session.add(JobEvent(job_id=record.id, user_id=boss.id, action="created", to_status="Pending", created_at=stamp))
        if record.mechanic_id:
            assignee = db.session.get(User, record.mechanic_id)
            db.session.add(JobEvent(job_id=record.id, user_id=boss.id, action="assigned", from_status="Pending", to_status="Assigned", note=f"Assigned to {assignee.name}", created_at=stamp + timedelta(minutes=5)))
        previous = "Assigned"
        for hours_ago, status in statuses:
            db.session.add(JobEvent(job_id=record.id, user_id=record.mechanic_id, action="status", from_status=previous, to_status=status, created_at=now - timedelta(hours=hours_ago)))
            previous = status
        for start_hours_ago, length_hours, work_done in entries:
            started = now - timedelta(hours=start_hours_ago)
            ended = None if length_hours is None else started + timedelta(hours=length_hours)
            db.session.add(WorkEntry(job_id=record.id, mechanic_id=record.mechanic_id, started_at=started, ended_at=ended, site=record.location, work_done=work_done))
        for name, quantity, unit_cost in parts:
            db.session.add(JobPart(job_id=record.id, name=name, quantity=quantity, unit_cost_cents=unit_cost, added_by=record.mechanic_id, created_at=now - timedelta(hours=2)))
        db.session.flush()
        # A job's checklist arrives with its technician (their phone has it before work starts).
        if record.mechanic_id:
            copy_checklist(record)
        db.session.flush()
        items = JobChecklistItem.query.filter_by(job_id=record.id).order_by(JobChecklistItem.position).all()
        # Ticks happen during the first visit (or an hour ago if there is no visit yet).
        ticked_at = now - timedelta(hours=entries[0][0]) + timedelta(minutes=30) if entries else now - timedelta(hours=1)
        for item in items[:ticked]:
            item.done, item.done_by, item.done_at = True, record.mechanic_id, ticked_at
        if record.status == "Completed":
            db.session.flush()
            fill_service_record(record)

    worksheet(excavator_job)
    worksheet(pump_job)
    worksheet(compressor_job, statuses=[(20, "Accepted")])
    worksheet(
        generator_job,
        statuses=[(26, "In Progress"), (23, "Paused"), (1, "In Progress")],
        entries=[(26, 3, "Drained the coolant and flushed the radiator."), (1, None, "Replacing the thermostat.")],
        # The thermostat's invoice isn't in yet: its cost shows as missing on the job's costing.
        parts=[("Coolant (L)", 8, 45000), ("Thermostat", 1, None)],
        ticked=1,
    )
    # Written with no signal in the plant room, and sent once Mitch's phone was back online.
    db.session.add(
        JobEvent(
            job_id=generator_job.id,
            user_id=mitch.id,
            action="note",
            note="No signal in the plant room. Coolant was 2 litres low before the flush.",
            created_at=now - timedelta(hours=25, minutes=20),
            synced_at=now - timedelta(hours=23, minutes=5),
        )
    )
    worksheet(
        mixer_job,
        statuses=[(30, "In Progress"), (27, "Paused")],
        entries=[(30, 2.5, "Measured vibration at 3 load levels; worn bearing on the drive side.")],
        parts=[("Bearing kit", 1, 520000)],
        ticked=2,
    )
    conveyor_job.charged_cents = 1200000
    worksheet(
        conveyor_job,
        statuses=[(72, "In Progress"), (70, "Completed")],
        entries=[(72, 2, "Realigned the belt and checked all guards; safety stops tested.")],
        parts=[("Belt fastener", 4, 35000)],
        ticked=3,
    )

    def service(service_type, problem, work_done, parts, solution, advice, customer, record, mechanic):
        created = ServiceRecord(
            machine_id=record.id, customer_id=customer.id, mechanic_id=mechanic.id, company_id=company.id, service_type=service_type,
            problem=problem, work_done=work_done, parts_replaced=parts, solution=solution, advice=advice,
        )
        db.session.add(created)
        db.session.flush()
        return created

    generator_service = service("Preventive maintenance", "Overheating after two hours.", "Inspected cooling system and cleaned radiator.", "Coolant filter", "Improved coolant flow.", "Check coolant level weekly.", abc, generator, mitch)
    excavator_service = service("Hydraulic system repair", "Hydraulic pressure drops under load.", "Replaced worn pressure hose and tested the system.", "High-pressure hose", "Restored normal hydraulic pressure.", "Inspect hose fittings every month.", abc, excavator, amina)
    compressor_service = service("Oil change and inspection", "Oil level below recommended mark.", "Changed oil, filter, and checked for leaks.", "Oil filter, 8L hydraulic oil", "Compressor returned to normal operation.", "Schedule the next oil change in 500 hours.", kenya, compressor, mitch)
    service("Repair", "Oil leak around the main seal.", "Removed the pump and documented the failed seal for replacement.", "Main seal pending", "Repair paused awaiting the replacement part.", "Keep the machine offline until repair is complete.", kenya, pump, mitch)
    service("Vibration diagnosis", "Abnormal vibration under load.", "Checked bearings and recorded measurements for follow-up.", "Bearing kit pending", "Further inspection scheduled.", "Avoid operating above half load.", xyz, mixer, brian)

    db.session.add_all(
        [
            Review(customer_id=abc.id, mechanic_id=mitch.id, machine_id=generator.id, company_id=company.id, service_record_id=generator_service.id, rating=5, comment="Mitch explained the problem clearly and fixed it quickly.", advice="Please check the radiator again during the next service."),
            Review(customer_id=kenya.id, mechanic_id=mitch.id, machine_id=compressor.id, company_id=company.id, service_record_id=compressor_service.id, rating=4, comment="Good service and clear updates throughout the visit.", advice="Send the next maintenance reminder early."),
            Review(customer_id=abc.id, mechanic_id=amina.id, machine_id=excavator.id, company_id=company.id, service_record_id=excavator_service.id, rating=5, comment="The excavator is working smoothly again.", advice="Keep the current inspection schedule."),
        ]
    )

    def stamp(user, shift, kind, place, at, on_job=None):
        db.session.add(
            LocationPoint(
                company_id=company.id, user_id=user.id, shift_id=shift.id, job_id=on_job.id if on_job else None,
                kind=kind, latitude=place[0], longitude=place[1], accuracy_m=15, recorded_at=at,
            )
        )

    def shifts(user, worked, consent=True):
        """Shifts as (hours ago clocked in, hours worked or None while still clocked in, (lat, lng))."""
        if consent:
            user.location_consent_at = now - timedelta(days=7)
        for started, hours, place in worked:
            shift = Shift(company_id=company.id, user_id=user.id, clocked_in_at=now - timedelta(hours=started))
            if hours is not None:
                shift.clocked_out_at = shift.clocked_in_at + timedelta(hours=hours)
            if hours and hours > 12:
                # A forgotten clock-out the manager corrected.
                shift.original_clocked_out_at = shift.clocked_out_at
                shift.clocked_out_at = shift.clocked_in_at + timedelta(hours=9)
                shift.edited_by, shift.edited_at = boss.id, shift.clocked_out_at + timedelta(hours=10)
            db.session.add(shift)
            db.session.flush()
            if consent and place:
                stamp(user, shift, "clock_in", place, shift.clocked_in_at)
                if shift.clocked_out_at:
                    stamp(user, shift, "clock_out", place, shift.clocked_out_at)

    # Mitch and Amina are clocked in; Brian is clocked out and hasn't agreed to location sharing yet.
    industrial_area, mombasa_road = (-1.3080, 36.8510), (-1.3330, 36.8890)
    shifts(mitch, [(50, 8, industrial_area), (26, 8.5, industrial_area), (1.5, None, industrial_area)])
    shifts(amina, [(27, 8, mombasa_road), (2, None, mombasa_road)])
    shifts(brian, [(75, 15, None), (30, 7.5, None)], consent=False)
    today_shift = Shift.query.filter_by(user_id=mitch.id, clocked_out_at=None).one()
    stamp(mitch, today_shift, "job_start", (-1.3083, 36.8506), now - timedelta(hours=1), generator_job)
    stamp(mitch, today_shift, "live", (-1.3085, 36.8503), now - timedelta(minutes=4), generator_job)

    add_signature(conveyor_job, brian, "Grace Wanjiru", now)

    # Forms: a load test certificate the generator service needs, an inspection certificate on
    # inspections (filled in on the conveyor's), and an internal safety check on repairs.
    company.logo_key, company.logo_content_type = demo_logo(company), "image/png"
    forms = {}
    for name, description, fields, attach, required, visible in FORMS:
        form = FormTemplate(
            company_id=company.id, name=name, description=description, required=required, customer_visible=visible,
            job_types=[value for value in attach if isinstance(value, str) and value in CHECKLISTS],
            service_ids=[services[value].id for value in attach if value in services],
        )
        db.session.add(form)
        db.session.flush()
        version = FormVersion(form_id=form.id, number=1, fields=fields, created_by=boss.id)
        db.session.add(version)
        db.session.flush()
        forms[name] = (form, version)
    certificate, version = forms["Inspection certificate"]
    done = now - timedelta(hours=70)
    db.session.add(
        FormSubmission(
            company_id=company.id, job_id=conveyor_job.id, form_id=certificate.id, version_id=version.id, machine_id=conveyor.id,
            status="completed", updated_at=done, updated_by=brian.id, completed_at=done, completed_by=brian.id,
            answers={
                "condition": "Good", "safe": "yes", "faults": "yes",
                "fault_notes": "Belt slightly out of line at the tail pulley; realigned and tensioned.",
                "next_due": (today + timedelta(days=182)).isoformat(), "signature": {"name": "Brian Kariuki"},
            },
        )
    )
    add_drawn(conveyor_job, brian, "form_signature", f"{certificate.id}:signature", done)

    # On the Business plan (every feature), paid monthly (a test-mode payment a week ago).
    paid = now - timedelta(days=7)
    db.session.add(
        Subscription(
            company_id=company.id, plan="business", interval="month", status="active",
            trial_ends_at=paid, current_period_end=add_period(paid, "month"), created_at=paid - timedelta(days=14),
            payment_token="test_card_4242", payment_method="Test card •••• 4242",
        )
    )
    db.session.add(
        Payment(
            company_id=company.id, user_id=boss.id, plan="business", interval="month", amount_cents=price_cents("business", "month"),
            currency=CURRENCY, provider="test", reference=f"pay_demo_{tag or 'first_month'}", status="paid", created_at=paid, paid_at=paid,
        )
    )

    requests = {}
    for subject, description, priority, status, customer, record in (
        ("Generator G-102 overheating issue", "The generator overheats and vibrates after extended use.", "High", "Submitted", abc, generator),
        ("Hydraulic leak inspection", "Please inspect the hydraulic line before the next production run.", "Medium", "Inspection booked", kenya, pump),
        ("Mixer vibration check", "The mixer vibrates when processing heavier batches.", "High", "Inspected", xyz, mixer),
    ):
        requests[subject] = ServiceRequest(
            customer_id=customer.id, company_id=company.id, machine_id=record.id, subject=subject, description=description,
            priority=priority, status=status, created_at=now - timedelta(days=4), updated_at=now - timedelta(days=2),
        )
        db.session.add(requests[subject])
    db.session.flush()

    # Visits customers booked: Kenya Motors' pump inspection in three days (10:00 in Nairobi), and
    # XYZ Factory's mixer inspection two days ago, whose findings are in (it books the repair next).
    leak = requests["Hydraulic leak inspection"]
    leak_visit = job(leak.subject, leak.description, leak.priority, "Assigned", 3, kenya, pump, amina, "Inspection")
    leak_visit.request_id, leak_visit.visit = leak.id, "inspection"
    leak_visit.scheduled_start = datetime.combine(today + timedelta(days=3), time(7, 0))
    leak_visit.scheduled_end = leak_visit.scheduled_start + timedelta(hours=2)
    worksheet(leak_visit)

    check = requests["Mixer vibration check"]
    check_visit = job(check.subject, check.description, check.priority, "Completed", -2, xyz, mixer, brian, "Inspection")
    check_visit.request_id, check_visit.visit = check.id, "inspection"
    check_visit.charged_cents = 650000
    check_visit.scheduled_start = (now - timedelta(hours=50)).replace(minute=0, second=0, microsecond=0)
    check_visit.scheduled_end = check_visit.scheduled_start + timedelta(hours=2)
    worksheet(
        check_visit,
        statuses=[(50, "In Progress"), (48, "Completed")],
        entries=[(50, 2, "Measured vibration at three loads. The motor mount is worn and the drive belt is loose.")],
        ticked=3,
    )
    findings = ServiceRecord.query.filter_by(job_id=check_visit.id).one()
    findings.problem = "Worn motor mount and a loose drive belt."
    findings.solution = "Tightened the drive belt for now."
    findings.advice = "Replace the motor mount within two weeks, and run below half load until then."
    add_signature(check_visit, brian, "Peter Odhiambo", now, hours_ago=48)
    check.inspected_at = now - timedelta(hours=48)
    for visit in (leak_visit, check_visit):
        JobEvent.query.filter_by(job_id=visit.id, action="created").one().note = "booked"

    # The chat: Kenya Motors asked for a quote; XYZ Factory is waiting on an answer.
    kenya_user = User.query.filter_by(customer_id=kenya.id).one()
    xyz_user = User.query.filter_by(customer_id=xyz.id).one()
    for customer, sender, from_customer, body, hours_ago, read in (
        (kenya, kenya_user, True, "Could you also quote for a new seal kit for the pump?", 30, True),
        (kenya, boss, False, "Yes: about KSh 12,500 fitted. Amina will confirm at the inspection.", 28, True),
        (xyz, xyz_user, True, "Thanks for the inspection. Can the repair be this week?", 3, False),
    ):
        db.session.add(
            CustomerMessage(
                company_id=company.id, customer_id=customer.id, sender_id=sender.id, from_customer=from_customer, body=body,
                created_at=now - timedelta(hours=hours_ago), read_at=now - timedelta(hours=hours_ago - 1) if read else None,
            )
        )

    abc_user = User.query.filter_by(customer_id=abc.id).one()
    for user, title, message, kind, is_read in (
        (boss, "New service request", "ABC Engineering submitted a generator service request.", "request", False),
        (boss, "Mitch completed a job", "Compressor C-55 maintenance was completed.", "status", True),
        (boss, "Customer review received", "ABC Engineering left a 5/5 review.", "review", False),
        (mitch, "New job assigned", "Service Generator G-102 was assigned to you.", "job", False),
        (mitch, "Customer review", "ABC Engineering rated your service 5/5.", "review", True),
        (amina, "New job assigned", "Inspect Excavator EX-01 was assigned to you.", "job", False),
        (abc_user, "Service completed", "Your compressor maintenance service is complete.", "status", False),
        (abc_user, "Review reminder", "Please leave a review for your completed service.", "review", False),
    ):
        db.session.add(Notification(user_id=user.id, title=title, message=message, type=kind, is_read=is_read))
    db.session.flush()
    return boss


def drawn_png():
    image = Image.new("RGBA", (480, 160), (255, 255, 255, 0))
    pen = ImageDraw.Draw(image)
    points = [(30 + x * 4, 95 - 38 * math.sin(x / 7) * math.exp(-x / 160) - (x % 23)) for x in range(105)]
    pen.line(points, fill=(23, 32, 51, 255), width=4, joint="curve")
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def add_drawn(job, mechanic, kind, form_field, at):
    """A drawn signature answering a form's question."""
    png = drawn_png()
    key = f"{job.company_id}/jobs/{job.id}/{kind}-{form_field.replace(':', '-')}-demo.png"
    storage().put(key, png, "image/png")
    db.session.add(
        JobFile(company_id=job.company_id, job_id=job.id, uploaded_by=mechanic.id, kind=kind, content_type="image/png",
                size_bytes=len(png), storage_key=key, original_name="signature.png", status="ready", created_at=at, form_field=form_field)
    )


def demo_logo(company):
    """A simple logo for the demo company's certificates and reports: "DK" on a blue tile."""
    image = Image.new("RGB", (360, 120), (255, 255, 255))
    pen = ImageDraw.Draw(image)
    pen.rounded_rectangle((0, 0, 120, 120), radius=24, fill=(11, 107, 220))
    initials, rest = "DK", "Engineering"  # the company's name, not text to translate
    pen.text((60, 60), initials, fill=(255, 255, 255), anchor="mm", font_size=56)
    pen.text((136, 60), rest, fill=(12, 22, 38), anchor="lm", font_size=40)
    out = io.BytesIO()
    image.save(out, "PNG")
    key = f"{company.id}/logo-demo.png"
    storage().put(key, out.getvalue(), "image/png")
    return key


def add_signature(job, mechanic, name, now, hours_ago=70):
    """The customer's sign-off on a completed job: a drawn signature stored like a real one."""
    png = drawn_png()
    key = f"{job.company_id}/jobs/{job.id}/signature-demo.png"
    storage().put(key, png, "image/png")
    db.session.add(
        JobFile(company_id=job.company_id, job_id=job.id, uploaded_by=mechanic.id, kind="signature", content_type="image/png",
                size_bytes=len(png), storage_key=key, original_name="signature.png", status="ready")
    )
    job.signed_by_name = name
    job.signed_at = now - timedelta(hours=hours_ago)
    db.session.add(JobEvent(job_id=job.id, user_id=mechanic.id, action="signed", note=f"Signed by {name}", created_at=job.signed_at))


def start_copy():
    """A visitor's private copy of the demo company. Expired copies are cleared out first."""
    purge_expired(limit=5)
    if Company.query.filter(Company.demo_expires_at > utcnow()).count() >= MAX_LIVE_COPIES:
        raise ValidationError(_("The demo is busy right now. Please try again in a few minutes."), 503)
    company = Company(name="DK Engineering", location="Nairobi", demo_expires_at=utcnow() + timedelta(hours=DEMO_HOURS))
    db.session.add(company)
    db.session.flush()
    populate(company, tag=secrets.token_hex(4))
    return company


def person_in(company_id, role):
    """The demo person shown for a role: the first boss, mechanic or customer created."""
    return User.query.filter_by(company_id=company_id, role=role).order_by(User.id).first()


def purge_expired(limit=None):
    """Delete demo copies whose time is up, with their files. Returns how many went."""
    query = Company.query.filter(Company.demo_expires_at <= utcnow()).order_by(Company.demo_expires_at)
    ids = [company.id for company in (query.limit(limit) if limit else query)]
    keys = []
    for company_id in ids:
        keys += delete_company(company_id)
    db.session.commit()
    delete_files(keys)
    return len(ids)
