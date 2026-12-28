# Security

What the app does to protect people's data, what was checked and how, what was found and fixed, and what is still open. Nothing here says the app is "100% secure" or "hack-proof": no software is. What couldn't be verified from the repository is listed under **Not verified** and is not counted as passed.

Last full check: 30 November 2026, branch `publish-readiness`. Related: [COST_SAFETY.md](COST_SAFETY.md) (what can cost money), [INCIDENT_RESPONSE.md](INCIDENT_RESPONSE.md) (when something goes wrong), [DEPLOYMENT.md](DEPLOYMENT.md), [ARCHITECTURE.md](ARCHITECTURE.md).

## Reporting a problem

There is no security contact address yet, and none is made up here. **Owner: set up a mailbox that someone reads, put its address here, and set `SECURITY_CONTACT` to it, before launch.** The app then serves `/.well-known/security.txt` (RFC 9116) with that contact; while it is unset, that file answers 404.

## What the app does

| Area | Behaviour (code under `backend/app`) |
| --- | --- |
| Passwords and sessions | Salted scrypt hashes, 8 characters at least. The session is two JWTs in httpOnly cookies (`Secure` in production, `SameSite=Lax`) with a CSRF token on every change. Access 30 minutes, refresh 7 days. Changing a password ends every other session and any reset link (`token_version`). |
| Two-step sign-in | A code from an authenticator app is needed by everyone in production (demo copies are exempt). The secret is stored encrypted with a key derived from `SECRET_KEY`; backup codes, remembered devices and calendar links are stored as hashes. Five wrong passwords or codes in a row lock the account for 15 minutes and email its owner (`services/two_factor.py`). |
| Guessing limits | Sign-in, reset, verification, feedback links and the paid-service paths are counted in the database (`auth_attempt`), so limits hold across restarts and processes (`services/rate_limit.py`). |
| Who sees what | Three roles (boss, technician, customer). Every query is scoped to the user's company; a customer's contacts can be limited from billing, approving quotes or asking for service (checked on the server); customers see only their own records; plan limits are enforced on the server. Each test fixture has two companies and checks that data doesn't cross (`tests/conftest.py`, `test_company_scoping.py`, `test_security.py`). |
| Input and output | Database access goes through SQLAlchemy; the only hand-written SQL is `PRAGMA foreign_keys=ON` and the health check's `select 1`. The front end never builds HTML from data (no `innerHTML`). Text holding markup or SQL is stored and returned as text (`test_injection_text_is_only_ever_text`). |
| Request size | No request body may be larger than the biggest allowed file plus 2 MB (`MAX_CONTENT_LENGTH`); uploads have their own tighter limits; bigger bodies get a 413. |
| Errors | An unexpected error is answered with a short message and no details; the details go to the log, and to Sentry if configured. |
| Headers | Every answer: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy` (location and camera for the app only; microphone and the rest off). Pages: a `Content-Security-Policy` (scripts only from the app itself, no framing, no plugins, connections only to the app and the file bucket when one is used). Production: HSTS for a year. JSON answers: `Cache-Control: no-store`. |
| Uploads | Only signed-in people. Photos, videos and documents must be on a list of types, and a file's first bytes must fit the type it was declared as (a web page sent as a "photo" is refused and removed); contents are not scanned for viruses. Size and length limits apply, with size and length limits and the plan's storage quota. Stored under a random server-chosen name. Documents download as attachments rather than opening in the page. |
| Payments | Paystack only. A checkout is started by a signed-in manager, the price comes from the server, live keys are refused for now, and webhooks must carry a valid HMAC-SHA512 signature and are counted once. The app stores Paystack's reference, token and a label such as "Visa •••• 4081", never a card number. |
| Service payments | Payments on a company's own invoices are records entered by a manager, never taken by the app; they can't be edited or deleted (a reversal cancels one), can't exceed the balance, and a reference can't repeat on an invoice. Every issue, payment and reversal is in the activity log. No payment provider is connected for these. |
| Platform owners | A separate access, not a company role: a manager account flagged `is_platform_admin`, which only the server command `flask make-platform-admin EMAIL` can set (`--remove` takes it away). No route or page can grant it. They see all companies' usage figures and can suspend a company (nobody in it can then sign in or use the API; nothing is deleted); both are in that company's activity log. They still need two-step sign-in. |
| M-Pesa prompts | Off until a company switches it on with its own Daraja details (stored encrypted, never shown again); live mode also needs `MPESA_ALLOW_PRODUCTION=1` on the server. A callback is not believed on its own: its address holds a random token, the amount must match, Safaricom is asked directly (STK query), each M-Pesa receipt is credited once, and anything that doesn't line up is held as "needs review" for the managers. Checked against Safaricom's sandbox on 2 December 2026: the token, a prompt accepted and the status query all worked through the app's own code. **Not yet seen for real**: a callback arriving from Safaricom, and a completed payment (the sandbox can't complete one with a test number); those parts are tested with a stand-in built from Safaricom's documented shapes. Safaricom limits bursts (30 calls a minute, 3 at once), so the app keeps its token, asks again when busy, and holds anything it couldn't confirm for review. |
| Outgoing webhooks | https only; the address is resolved and refused if it is private, loopback, link-local or reserved, when saved and again when sent; redirects aren't followed; time limits. Each delivery is signed (HMAC-SHA256 over the timestamp and body). |
| Secrets | In production the app refuses to start with a `SECRET_KEY` or `JWT_SECRET_KEY` under 32 characters or a placeholder, with no `CORS_ORIGINS` or `*`, without `DATABASE_URL`, or with an `APP_URL` that isn't https. Nothing secret is committed. Workflows have read-only tokens. |

## Checks run on this branch

| Check | Result |
| --- | --- |
| Backend tests (`pytest`, SQLite) | 1,259 passed, 1 skipped (a backup-and-restore round trip that needs PostgreSQL and `pg_dump`) |
| Hardening tests, `tests/test_hardening.py`: forged and tampered tokens refused; injection text stays text; unexpected errors give no details; headers on every answer and the policy on pages; the routing budget; the 25-point cap; lists capped at 1,000 rows; the request-size ceiling | 9 passed |
| Browser tests, chromium (`npm run e2e`) | 108 passed (Chromium, 7 minutes); the same suite runs on Firefox, WebKit and a phone profile in CI |
| Dependencies, Python: `pip-audit` on the pinned files and on every installed package, direct and indirect (59) | No known vulnerabilities |
| Dependencies, JavaScript: `npm audit` | Shipped packages: 0. Including build tools: 4 moderate, all in the build-time chain `vite-plugin-pwa` → `workbox-build` → `glob` / `minimatch`; none reaches users. The fix is a major-version change of `vite-plugin-pwa`, not made here |
| Secrets: pattern scan of the whole git history (keys, tokens, private keys, `.env` files) | No keys or tokens found. The scan reads text only, so it missed a data file: see "Git history" under Findings |
| Content policy on the real built app (served by Flask, Chromium): each role's pages, a photo upload, the service worker | 0 violations |
| Accessibility: axe-core 4.14.1, WCAG 2.0 and 2.1 A and AA rules, 26 page states (public pages, manager, technician on a phone, customer, the job page in the dark theme) | 0 violations after fixes. 268 flagged elements before: colour contrast and visible text missing from a control's name. Automated rules find only part of the problems; no screen-reader or keyboard-only walk-through was done Run again on 28 December over 125 page states (every menu page for a manager, a technician and a customer, light and dark, and the technician's on a phone): 0 violations after fixing text colours and one table (PP-23 in PRE_PILOT_AUDIT.md) |
| Frontend checks: `build`, `i18n:check` (1,901 texts, all in Kiswahili), `types:check`, `rtl:check` | Pass |

## Findings

Severity is my judgement for this app, not a score from a scanner. "Cost" is whether the finding could run up a bill.

| Finding | Severity | Where | How it could be used | Fix | Cost | Status |
| --- | --- | --- | --- | --- | --- | --- |
| No content policy or permissions policy | Medium (depth) | Every page | A script-injection mistake elsewhere would run unchecked | Headers added; verified on the real build | None | Fixed |
| Known advisories in pinned Python packages (17 in four packages, plus pytest for development) | Per advisory | `requirements*.txt` | Published flaws in Flask 3.0.3, Flask-Cors 4.0.2, python-dotenv 1.0.1, Werkzeug 3.0.6 and pytest 8.3.3 | Flask 3.1.3, Flask-Cors 6.0.0, python-dotenv 1.2.2, Werkzeug 3.1.9, pytest 9.0.3; tests pass; `pip-audit` clean | None | Fixed |
| Drive-time lookups unbounded | Medium | Route planner | A manager (or a script with a manager's session) pressing "plan" repeatedly spends the routing provider's quota | 25 points per call; budget per company (20 a minute, 300 a day) and per site (35 and 450); then straight-line estimates | Yes | Fixed |
| Maps came from OpenStreetMap's public server | Medium for production | `frontend/src/lib/mapTiles.ts` | Its usage policy rules out a busy site; it can block the app's maps | They come from OpenFreeMap (free, business use allowed, no uptime promise); `VITE_MAP_TILE_URL` switches to another provider | No | Fixed |
| Workflows used the default token permissions | Low | `.github/workflows` | A compromised step could write to the repository | `permissions: contents: read` on all three workflows | None | Fixed |
| No ceiling on the size of an ordinary request body | Low | `app/__init__.py` | A very large body ties up a worker and memory | `MAX_CONTENT_LENGTH` set from the largest allowed file; tested | None | Fixed |
| Uploads were checked by declared type only | Medium | `services/storage.py`, upload confirm steps | A harmful file (a web page, a program) uploaded as a "photo" | The first bytes must match the declared type; mismatches are deleted. Virus scanning is still not done | None | Fixed (partly) |
| Lists without a page returned every row | Low | `utils/pages.py` | A large company's list slows or exhausts the server | Capped at 1,000 rows unless paged | None | Fixed |
| Checkout address followed whatever the server sent | Low | `lib/route.ts` | A bad address could send the browser to a non-https page | Only `https://` addresses are followed | None | Fixed |
| Colour contrast and control names failed WCAG AA | Medium (access) | Many pages | People with low vision or screen readers can't read or name parts of the app | Tokens and rules adjusted; names include the visible text | None | Fixed (automated checks only) |
| Backups do nothing until the owner sets `BACKUP_*` secrets | **High** | `backup.yml`, `restore-test.yml` | A lost database has no copy | Both jobs now fail (red) every run until the secrets are set, instead of showing green | Small | **Open: owner sets the secrets** |
| Privacy policy and terms are placeholders | **Blocker** | `backend/legal` | Collecting personal data without a lawful notice | Cannot be fixed in code: needs the owner's details and a lawyer | None | **Open: owner and lawyer** |
| GitHub secret scanning, push protection and Dependabot alerts are off; `main` has no branch protection | High | Repository settings | A leaked key goes unnoticed; a broken change can reach `main` | Settings the owner must change (no code change). Re-checked 23 December 2026: all still off. These settings can't be changed from Claude's session (GitHub API refused) | None | **Open: owner** |
| Photos, videos and documents aren't in the database backups | High | File bucket | Deleting or losing the bucket loses every photo and signature | The nightly backup now copies them to the backup bucket once uploads are in a bucket and the `PHOTOS_*` secrets are set (SETUP.md, *Backups*) | Small | Code done; **open: owner sets the secrets** |
| Git history: early commits hold files that should not be public (a vendored virtual environment and local development data). An earlier version of this page wrongly said third-party files only | **High** while the repository is public | History | Anyone can read old commits | Owner: make the repository private, and change any password that was used in early development. Rewriting the branches is not enough by itself: GitHub keeps old commits under pull requests. The `Security` workflow now refuses new files of these kinds | None | **Open: owner** |
| Pillow 13.0.0, CVE-2026-137940 (a crash in `ImageMath`) | Low | `requirements.txt` | Not reachable: the app never uses `ImageMath` | None published on 27 December 2026; the weekly package check carries an exception to remove once there is one | None | Accepted for now |

## Not verified

Each of these could not be checked from here and is not counted as passed:

- A test by anyone outside the project: no outside penetration test, no scanner (such as OWASP ZAP) run against a deployed copy, no load test of a deployed copy (a local one is in SETUP.md, *How many people it can carry*).
- A deployed instance: HTTPS and the domain, the production environment settings, email delivery (SPF, DKIM, DMARC), Sentry alerts, uptime monitoring and billing alerts.
- Backups of the production database (their secrets aren't set). The backup and restore themselves were verified on a throwaway Postgres 16 database on 23 December 2026: [BACKUP_RESTORE_VERIFICATION.md](BACKUP_RESTORE_VERIFICATION.md).
- Real phones (Android and iPhone), the offline queue on a bad network, a screen reader.
- Payments with real money (and refunds, VAT); live keys are refused by the app for now.
- Whether the privacy policy, terms and the app's handling meet Kenya's Data Protection Act (or any other law).
- The Kiswahili translation by a fluent reader.

## Personal data (for the lawyer)

What the app holds, from the code. It is not a legal assessment.

| Data | Whose | Why | Kept |
| --- | --- | --- | --- |
| Name, email, password hash, encrypted authenticator secret, backup-code hashes | Staff and customer contacts with a sign-in | Sign-in | While the account exists |
| Name, email, phone, address, map position of a site | A company's customers | Booking and doing jobs | Until the company removes them or its account is deleted |
| Photos, videos, documents, drawn signature and printed name at sign-off, service notes | Customers' sites and equipment; technicians | The job record | Same |
| Clock-in and clock-out times, and location points while on shift (only after the person consents) | Technicians | Dispatch and timesheets | Live points 30 days; shift times with the company's records |
| Activity log (who did what, the visitor's address) | Staff | Security | 12 months |
| Sign-in and reset counters (keyed by address or email) | Visitors | Limits on guessing | 1 day |
| Plan, payment reference and token, card label | Managers who pay | Billing | While the company's subscription records exist |
| Text-message opt-outs and the phone numbers texts go to | Customers | Reminders | With the customer |

A manager can download the company's data as a ZIP (recorded in the activity log). A manager can ask to delete the company; it is removed after a 30-day wait, files included (`services/company_data.py`). Anyone signed in can download their own personal data under **Settings → Your personal data** (one JSON file: account, shifts, locations, time off, work entries, job history they made, messages they sent, notifications and their activity log; never passwords or two-step keys; recorded in the activity log). A technician or customer can **Ask to delete my account** there: the company's managers get a notice and remove them (Team or Customers); the app doesn't delete anyone by itself.

Who receives data: see "What leaves the system" in [ARCHITECTURE.md](ARCHITECTURE.md). For the privacy notice that table matters most: the hosting provider, the email and text providers, Paystack, the file bucket, Sentry if used, the alert service of a technician's phone (it can't read the alerts), OpenRouteService (the coordinates of job sites go there to get drive times) and the map tile server (each visitor's address goes there when a map is shown).
