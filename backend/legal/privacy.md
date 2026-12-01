Version: draft-2

# Privacy policy

> **Draft for legal review.** This describes what the software actually does. It has not been reviewed by a lawyer, and the parts in [square brackets] must be filled in by the business that runs the service. Do not publish it as final until a qualified Kenyan data-protection professional has checked it against the Data Protection Act, 2019.

## Who we are

MechanicPro is run by [legal name of the business], [registered address], [registration number], contact: [privacy contact email]. [Data Protection Commissioner (ODPC) registration number, if registered.]

There are two roles. A **service company** (your employer or the company that services your equipment) uses MechanicPro to run its business and decides what it records about its technicians and customers. We run the software for it. For the account and billing details of the service company itself, we decide what is collected and why. [A lawyer should confirm this split of roles.]

## What is stored

- **Accounts:** name, email address, a salted hash of the password, role, language, and the setup for two-step sign-in (the secret is stored encrypted; backup codes and remembered devices are stored as hashes).
- **Customers and equipment (entered by the service company):** customer names, emails, phone numbers, site addresses and map positions; equipment records, service history, notes, documents.
- **Jobs and visits:** descriptions, technician notes, parts used, time worked, photos, videos, checklists and forms, the customer's printed name and drawn signature at sign-off, ratings and comments.
- **Quotations, invoices and payments recorded by the company:** items, amounts, dates, payment method and reference. We do not store card numbers.
- **Technicians' location:** clock-in and clock-out times, and position points while a technician is clocked in, only after that person agrees. Live points are deleted after 30 days.
- **Security records:** an activity log (who did what, and the network address of the request), kept 12 months; counters that limit repeated sign-in attempts, kept one day.
- **Messages:** chat between a customer and the service company, and notifications. Text messages are sent only if the company switches them on and the customer has not opted out.

## Why

To provide the service: sign-in, running jobs, keeping service records, quotations and invoices, reminders, reports. To keep it secure: limiting guessing, spotting abuse, keeping a log of security-relevant actions. To bill service companies for their plan.

## Who sees it

People in the same service company see its data according to their role (managers, technicians, customers see only what applies to them). A customer sees only their own equipment, jobs, quotations and invoices. Other service companies never see it. Our staff can see usage figures for every company and can suspend one; they do not read a company's jobs or customers in the normal course of work. [Confirm support-access practice.]

## Who else receives data

We use these providers to run the service: [hosting provider and region], [email provider], [text-message provider, if used], Paystack (plan payments), [file storage provider and region], Sentry (error reports, if used: stack traces only, no request bodies), OpenRouteService (the coordinates of job sites, to work out driving times, if the company uses route planning), and a map tile provider (each visitor's network address is sent to it when a map is shown). Some of these may process data outside Kenya. [A lawyer should assess cross-border transfers and the contracts with each provider.]

## How long

Data stays while the company's account exists. A company can ask to delete its account: it is removed after a 30-day wait, files included. Activity log entries are removed after 12 months and live location points after 30 days. Backups are kept for [retention period].

## Your rights

You can ask the service company that holds your data to give you a copy, correct it, or delete it. A manager can download all the company's data as an export. For account and billing data we hold ourselves, write to [privacy contact email]. You may also complain to the Office of the Data Protection Commissioner of Kenya.

## Cookies

The app uses only the cookies it needs to keep you signed in and to protect against forged requests. It does not use advertising or tracking cookies.

## Security

Passwords are hashed, sign-in needs a second step, and data is separated per company. No system is perfectly secure: if something goes wrong that affects your data we will tell the service company and, where the law requires, the Commissioner. See SECURITY.md in the project for technical detail.

## Changes

When this policy changes, its version changes and people are asked to agree again.
