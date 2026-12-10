# API

Two APIs live in one Flask app: the one the web app uses (`/api/...`, signed in with cookies), and the versioned public API for other systems (`/api/v1`, with API keys). Setup of keys, scopes and webhooks is in [SETUP.md](SETUP.md#calendar-feeds-api-and-webhooks); this page is the conventions and where to look.

## The web app's API

One file per area in `backend/app/routes/`: `auth` (sign-in, two-step codes, invitations, password reset), `company` (settings, activity log, export, deletion), `jobs`, `worksheet`, `media`, `equipment` and `machines`, `customers`, `requests`, `messages`, `shifts` and `location`, `reports` and `insights`, `routes`, `forms`, `checklists`, `catalog` and `services`, `billing`, `invoicing` (quotations, invoices, payments recorded by hand), `mpesa` (customers paying an invoice by M-Pesa), `assistant` (the AI assistant on jobs), `timeoff`, `notifications`, `reviews` and `feedback`, `maintenance` (the daily run), `legal`, `demo`, `platform` (the platform owners' page), and the Business-plan areas (`automations`, `custom`, `branches`, `integrations`, `sms`, `reliability`, `skills`). The code is the list of endpoints.

- **Sign-in.** Cookies. A change (`POST`, `PUT`, `PATCH`, `DELETE`) must send the CSRF token as the `X-CSRF-TOKEN` header. Without a valid session the answer is `401`; a wrong role, a plan without the feature, or a record in another company is refused (`403` or `404`, never the record).
- **Answers.** JSON. A refusal is `{"error": "..."}` in the person's language, with the HTTP status that fits. An unexpected failure is `500` with a generic message: details go to the log and Sentry, never to the caller.
- **Lists.** `?page=` and `?per_page=` (at most 200), `?q=` to search (at most 100 characters, wildcards taken literally). With no `?page=`, a list returns at most its first 1,000 rows (`MAX_UNPAGED`); ask by page for the rest.
- **Sizes.** Photos 10 MB, videos 50 MB and 60 seconds, documents 25 MB (`MAX_PHOTO_MB`, `MAX_VIDEO_MB`, `MAX_DOCUMENT_MB`, `MAX_VIDEO_SECONDS`), and a company's storage by its plan.
- **Limits.** Sign-in, sign-up, password reset and emails, demo copies, data exports, feedback links, routing, the public API, and per person uploads, PDFs, chat messages, service requests, invitations, M-Pesa prompts and the assistant are rate limited (SETUP.md, Environment variables; [COST_SAFETY.md](COST_SAFETY.md)). Over a limit: `429`.
- **Compression.** A JSON answer over 1 KB is sent gzipped to a client that sends `Accept-Encoding: gzip` (sign-in answers never are).
- **Own data.** `GET /api/users/me/export` returns the signed-in person's own data as a JSON download; `POST /api/users/me/deletion-request` (technicians and customers) tells the company's managers. Both are limited by `EXPORT_RATE_LIMIT` per person.
- **Text message replies.** `/api/sms/inbound/<SMS_INBOUND_TOKEN>` takes STOP/START replies from Africa's Talking, Twilio and WhatsApp (see SETUP.md, Text messages); 404 without the token.
- **security.txt.** `/.well-known/security.txt` when `SECURITY_CONTACT` is set; 404 otherwise.
- **Changes from phones.** The offline layer sends each change once, with its own ID, so a repeat after a lost answer does nothing twice.

## The public API, `/api/v1`

`Authorization: Bearer mp_...`, an owner-made key with scopes (`jobs:read`, `jobs:write`, `equipment:read`, `customers:read`, `requests:read`), on the Business plan. Jobs (list, read, create, edit details), equipment, customers and requests (list, read). Limited to the key's company, 120 requests a minute and 5,000 a day per key (`API_RATE_LIMIT`), and every change is in the activity log. Statuses stay with people in the app. `GET /api/v1` describes it, and the **API & Integrations** page documents it for owners.

## Webhooks

`job.created`, `job.assigned`, `job.status_changed`, `job.completed`, `request.created`, as JSON. Check the signature before trusting one:

```
X-MechanicPro-Event: job.completed
X-MechanicPro-Delivery: 123
X-MechanicPro-Timestamp: 1767225600
X-MechanicPro-Signature: sha256=<HMAC-SHA256(secret, "<timestamp>.<body>")>
```

An endpoint must answer 2xx within 8 seconds; otherwise the delivery is tried again after 1, 5, 30, 120 and 720 minutes, then given up. Redirects are not followed. The same delivery can arrive twice, so ignore a delivery ID you have already had.

## Other addresses

- `/api/health`: `{"status": "ok", "database": "ok", "version": ...}`; `503` if the database doesn't answer. For the host's health check and an uptime monitor.
- `/api/calendar/<token>.ics`: a technician's private calendar feed (the link is the key; a new link ends the old one).
- `/api/cron/daily` and `/api/cron/webhooks`: scheduled work, with `Authorization: Bearer <CRON_SECRET>`; they don't exist without `CRON_SECRET`.
- `/api/feedback/<token>`: the one-time link a customer rates a job with.
