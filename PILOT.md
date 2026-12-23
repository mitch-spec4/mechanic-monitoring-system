# First-company pilot: 30 days

The pilot scope, how it is checked, what you (the owner) must do before it starts, the four weeks, and how the company reports problems. Where things stand today: [PRODUCTION_READINESS_REPORT.md](PRODUCTION_READINESS_REPORT.md). Other docs hold the detail: [DEPLOYMENT.md](DEPLOYMENT.md), [SETUP.md](SETUP.md), [SECURITY.md](SECURITY.md), [INCIDENT_RESPONSE.md](INCIDENT_RESPONSE.md).

## Scope

In: everything on the acceptance list below. **Not switched on for the pilot:** plan payments (Paystack), M-Pesa, text messages, WhatsApp, the AI assistant, the public API. All of these are off by default and need no action. Keep the company on a trial (step 6 below) so nobody pays during the pilot.

## Acceptance list and how each item is checked

Every item already exists in the app. Each one is checked by an automated browser test (Chrome on a desktop and on a phone) that runs on every change in CI, and by backend tests.

| The company can… | Where in the app | Browser test (`frontend/e2e/`) |
| --- | --- | --- |
| Use its own workspace, and see no other company's data | Sign-up, sign-in with two-step codes | `onboarding`, `auth`, `security`; backend `test_company_scoping.py`, `test_security.py` |
| Manage its technicians and customers | Technicians, Customers | `people`, `boss` |
| Register its equipment | Equipment → Add equipment | `boss`, `equipment` |
| Submit and manage service requests | Customer: Request service; manager: Service Requests | `customer`, `booking`, `boss` |
| Assign technicians to jobs and sites | Jobs → assign; customer sites | `boss`, `scheduling`, `mechanic` |
| Record inspections and diagnosed problems | Job worksheet: checklist, forms, problem | `worksheet`, `forms`, `services` |
| Record completed repairs and replacement parts | Job worksheet: parts, time, summary, complete with signature | `worksheet`, `mechanic`, `media` |
| Add maintenance recommendations | Worksheet "advice", equipment maintenance plans | `worksheet`, `equipment` |
| See an equipment's full service history | Equipment page; customer's Service history | `equipment`, `people`, `worksheet` |
| Get important notifications | Notifications (and email once email is set up) | `boss`, `worksheet` |
| Review completed services | Customer: Leave review; a low rating alerts the managers | `worksheet` |

## Before the pilot (owner)

| Step | You (owner) | Done when |
| --- | --- | --- |
| **1** | Merge the open pull requests. Turn on secret scanning, push protection and Dependabot alerts (GitHub → Settings → Code security). Protect `main` (pull requests and green CI required). | `main` has everything; CI is green |
| **2** | Render: **New → Blueprint** from this repository (SETUP.md, *Deploying to Render*; about $15 a month, no free tier). It starts as staging. Create a Cloudflare R2 bucket and set `STORAGE_BACKEND=s3` (SETUP.md, *File storage*): photos and videos are then downloaded from R2, which doesn't charge for downloads, instead of counting against Render's bandwidth. Sign in and try the demo company end to end. | `https://<app>.onrender.com/api/health` answers `"status": "ok"` |
| **3** | **Email** (needed for production: the app won't start in production without it). Verify a sending domain with your provider (SPF and DKIM), then set `EMAIL_BACKEND=smtp`, `SMTP_*`, `EMAIL_FROM`. **Backups:** create the bucket and set the `BACKUP_*` secrets, run **Actions → Backup**, then **Restore test**. | A test invitation arrives; both backup jobs are green (they fail red until set up) |
| **4** | **Monitoring:** an uptime check on `/api/health` (free tier of any uptime service), Render's failure emails, `SENTRY_DSN` if you use Sentry. **Legal:** your privacy notice and terms in `backend/legal/` (a lawyer's review, or at least a signed pilot agreement with the company that covers their data). Set `SECURITY_CONTACT` and `SUPPORT_EMAIL` (where **Settings → Report a problem** sends reports). | Turning the app off sends you an alert |
| **5** | Switch to `APP_ENV=production` (DEPLOYMENT.md, *In order*). Make yourself platform owner: `flask make-platform-admin you@…` in Render's shell. Do the *Checks after a deploy* in DEPLOYMENT.md. Do a full rehearsal with a throwaway company: request → job → worksheet → complete → review. | Every check passes on the live address |
| **6** | The company signs up (below). On the platform page, give it trial days for the pilot's length. Walk the manager through the first job. | The company's first real job is completed and reviewed |

**What blocks the date** (none of these can be done in code): the hosting account and its monthly cost, a domain for sending email, and the legal text. If email isn't working, the pilot can't use production. Don't run real customers on staging: in staging, sign-in and invitation links appear in the log. Move the start date rather than skip this.

## The four weeks

| Week | Focus | The company does | You (owner) check |
| --- | --- | --- | --- |
| **1** | Onboarding | Sign-up, invitations, equipment of the first customers, training ([COMPANY_ONBOARDING.md](COMPANY_ONBOARDING.md), [MANAGER_TRAINING.md](MANAGER_TRAINING.md), [TECHNICIAN_TRAINING.md](TECHNICIAN_TRAINING.md)) | Everyone can sign in; one job completed end to end; the first nightly backup is green |
| **2** | Real jobs | All new jobs in the app: worksheets, parts, technician time, signatures | Jobs aren't kept on paper "as well"; problem reports handled on time |
| **3** | Field conditions | Work at sites with poor signal (offline), maintenance plans, reports, the customers' portal | No lost offline work; reminders arrive; report figures match the company's own count for a week |
| **4** | Assessment | Feedback session; decide whether to continue | Open problems listed with dates; the company's data exported and handed to them |

## Instructions for the pilot company

Send [COMPANY_ONBOARDING.md](COMPANY_ONBOARDING.md) to the company's manager, with the address of the app. In short:

1. **Sign up** at the address → *Get started*. Use the company's name and your work email, then confirm the email we send.
2. **Two-step sign-in** is required: scan the code with an authenticator app (Google Authenticator, Microsoft Authenticator…), then **keep the backup codes** somewhere safe.
3. **Settings:** your time zone, currency and language (English or Kiswahili), and your opening hours under *Online booking*.
4. **Technicians → Invite** each technician by email. They install the app from their phone's browser (*Add to Home screen*) and can work offline; changes sync when the signal returns.
5. **Customers → Invite** each customer. Add their **sites** (locations) and **equipment** (*Equipment → Add equipment*), with serial numbers.
6. **Customers request service** from their dashboard, or you create the job yourself. Open the job, **assign a technician** and a time.
7. **The technician** opens the job's **worksheet**: starts the timer, ticks the checklist, records the problem, the parts used and the work done, adds photos, writes the advice for the customer, then **completes the job** with the customer's signature.
8. **The customer** sees the work on their dashboard and **leaves a review**. A rating of 1 or 2 alerts every manager.
9. **History:** every equipment's page lists its jobs, parts, readings and documents.

## Feedback and support during the pilot

- **One channel:** **Settings → Report a problem** in the app, by anyone (details in [PILOT_FEEDBACK.md](PILOT_FEEDBACK.md)). It emails `SUPPORT_EMAIL`. For urgent problems, also give the manager a phone or WhatsApp number: `<owner's number>`. **Owner: fill this in before sending the instructions.**
- **Response times:** cannot sign in, data looks wrong, or another company's data is visible: **same day**, and follow [INCIDENT_RESPONSE.md](INCIDENT_RESPONSE.md). Anything that blocks a job: next working day. Everything else: the weekly review.
- **Track every report** as a GitHub issue with the *Pilot feedback* form (Issues → New issue). Leave customer names and personal details out of issues: the repository is public.
- **Weekly 30-minute review** with the company's manager. Their customers' ratings show on the team list and in Notifications.
