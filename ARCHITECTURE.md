# Architecture

How MechanicPro fits together, as it is in the code. Setup steps are in [SETUP.md](SETUP.md); the API's conventions are in [API.md](API.md); what is protected and how is in [SECURITY.md](SECURITY.md).

## The pieces

| Part | What it is | Where |
| --- | --- | --- |
| Web app | React and TypeScript (Vite). One page app; its pages live after `#` in the address, so any static host can serve it. English and Kiswahili, light and dark, right-to-left ready. | `frontend/src` |
| Technician's phone app | The same web app, installable (PWA). A service worker keeps the app's own files; a separate offline layer keeps the technician's jobs and queues every change they make with no signal (IndexedDB), then sends each once. | `frontend/src/sw.ts`, `frontend/src/offline` |
| API | Flask, one blueprint per area, business rules in services. SQLAlchemy models, Alembic migrations. | `backend/app` (`routes`, `services`, `models`, `utils`), `backend/migrations` |
| Database | PostgreSQL in production, SQLite for development and tests. | `DATABASE_URL` |
| Files | Photos, videos, documents, signatures: on the server's disk, or in any S3-compatible bucket. | `backend/app/services/storage.py` |
| One image | The Dockerfile builds the web app and serves it, with the API, from one address with gunicorn, so sign-in cookies stay first-party. | `Dockerfile`, `backend/scripts/start.sh` |
| Hosting | `render.yaml` describes the app, its database and the daily run on Render. Any host that runs the image works. | `render.yaml` |

## Who can do what

Three roles (manager, technician, customer) and, on the Business plan, branch managers. Every record belongs to a company; most also belong to a branch. The backend decides, never the screen: a route names the roles it accepts (`@roles(...)`), looks every record up by its own company, and refuses plan features the company hasn't got (`require_feature`).

- **Company isolation.** Every query is filtered by the signed-in person's company. `backend/tests/test_company_scoping.py` signs in as a person from another company and tries every route that takes an ID, and a second test fails if a new such route isn't added to it.
- **Branches.** A branch manager's requests only ever see their branch. This is applied once for every query (`backend/app/services/branches.py`), not route by route.
- **Plans.** What a company can use (technicians, storage, features) comes from its subscription (`backend/app/services/plans.py`). The browser's idea of the plan is never trusted.

## Quotes and invoices

Managers write quotes and invoices for their customers (`/api/invoicing`, `routes/invoicing.py`, `services/invoicing.py`). Money is whole cents; the discount comes off the lines, then the company's tax rate (set by the owner, default 0) is added. A quote goes Draft, Sent, then the customer approves or rejects it by typing their name; an approved quote becomes one invoice. An invoice is Draft until issued; issuing gives it the next number (INV-0001, no gaps) and freezes it. Payments are **records** a manager enters after receiving money (cash, bank transfer, M-Pesa, card, other): nothing here charges anyone. They are never edited or deleted; a mistake is cancelled by a reversal row. The same reference can't be entered twice on an invoice, and a payment can't exceed the balance. Customers see only their own sent quotes and issued invoices; branch managers only their branch's. Live payment providers are not connected.

## Money in, time and travel

Customers can pay an issued invoice with an M-Pesa prompt (`services/mpesa.py`, off by default, each company's own Daraja details; see SECURITY.md for how a callback is trusted). A technician's "On my way" and "I've arrived" are timestamps on the job (travel time is the gap), sent through the offline queue like other changes. Days a technician is away (`/api/time-off`) rank them last in suggestions and warn when assigning them. The manager's insights show billed, collected, owed, overdue and quote approvals.

## Platform owners

`/api/platform` (`routes/platform.py`, `services/platform.py`) is for the people who run the service, not for a company's managers. Access is a flag on a manager account that only `flask make-platform-admin EMAIL` sets. It shows every company's plan, people, storage and texts, the plan income at list price, failed payments and sign-in trouble, and can suspend or reactivate a company. Errors, hosting costs and database size are not kept in the app (Sentry and the hosting dashboard have them). Suspending never deletes data; the company's people are refused at sign-in and on every request until it is reactivated.

## Sign-in and sessions

Passwords are hashed. Everyone signs in with a code from an authenticator app as well (with backup codes, and "remember this device"); five wrong codes lock the account for a while. The session is two JWTs in httpOnly cookies (`Secure` in production, `SameSite=Lax`) with a CSRF token on every change. Access tokens last 30 minutes, refresh tokens 7 days (`JWT_ACCESS_MINUTES`, `JWT_REFRESH_MINUTES`). Details: [SECURITY.md](SECURITY.md).

## What leaves the system

| To | What | How it is protected |
| --- | --- | --- |
| Email provider (SMTP) | Confirmation, reset, invitation, reminder and notification emails | Needs `SMTP_HOST` and `EMAIL_FROM` in production; sending is rate limited |
| The phone's alert service (Google, Apple, Mozilla or Microsoft) | Job alerts (the job's title), if the technician turned them on | Encrypted for that phone, so the service can't read them; the server sends to these companies' addresses only |
| SMS provider (Africa's Talking or Twilio) | Booking reminders, "on my way", service due | Off until a manager switches it on; a monthly cap per plan; `log` mode sends nothing |
| WhatsApp (Meta) | The same texts, if WhatsApp is set up as the message service | Off until its token is set |
| Safaricom (M-Pesa) | The phone number and amount of an invoice payment | Off until a company adds its own details; sandbox only for now; secrets stored encrypted |
| Anthropic (AI assistant) | The question, the job's description and checklist, the equipment's notes and last three services. No customer names or contacts, unless someone typed them there | Off without a key and until the company switches it on; caps per person, company and site |
| Bucket (S3-compatible) | Files, and nightly database backups | Signed addresses; keys only on the server |
| Paystack | Plan payments | Test keys only for now (live keys are refused); webhooks are verified and counted once |
| OpenRouteService | Driving times for route planning | Key stays on the server; a budget per company and per site; 25 points at most |
| A customer's own server | Signed webhooks for job and request events | https only; the address is checked when saved and again when sent; no redirects; time limits |
| Sentry | Error reports, if `SENTRY_DSN` is set | Stack trace and request path only: no cookies, body or visitor address |
| OpenFreeMap | Which part of the map is being looked at, and the visitor's internet address: the browser fetches the map from it directly. Not the pins, names or jobs | `VITE_MAP_TILE_URL` uses another provider instead |

## Background work

There is no worker process. Two scheduled calls do it, each with `Authorization: Bearer <CRON_SECRET>`:

- `/api/cron/daily`: reminders, maintenance jobs, certificate expiry, automations, billing renewals, demo and deleted-company clean-up, retrying webhooks. Render's cron job calls it every night (`render.yaml`).
- `/api/cron/webhooks`: webhook retries that are due. Add a scheduler for it if you use webhooks (SETUP.md, Calendar feeds, API and webhooks); the daily call retries them too.

New webhook deliveries are sent right after the response that caused them has gone, so nobody waits on a customer's server.

## Tests and checks

`pytest` (about 1,250 tests, on SQLite and PostgreSQL), Playwright browser tests (about 108, in Chromium, Firefox, WebKit, a phone-sized Chromium, and on Windows), a Docker build that is started and probed, a check that the migrations match the models, and a check that every message has Kiswahili. `.github/workflows/ci.yml`; the steps are in SETUP.md, Checks.
