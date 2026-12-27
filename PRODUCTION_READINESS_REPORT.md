# Production readiness report, 23 December 2026

## Decision: NOT READY FOR PILOT (blocked on owner items, not on code)

The software is in a state to pilot: no open Critical or High code issues, verified company isolation, a backup and restore that works, and 94% backend test coverage. But four acceptance criteria depend on things only the owner can do, and none is done yet: **production deployment**, **email**, **production backups** and **the legal text**. Real-phone offline testing hasn't happened either.

It becomes **READY WITH DOCUMENTED LIMITATIONS** when the items under *Owner actions before day 1* are done and checked. The limitations that remain are listed at the end.

## 1. Starting condition

`main` at `cf2da49`: the features on the pilot acceptance list existed and CI was green. Backups had never run (no secrets); the licence fix wasn't on `main`; there was no way for a company to report problems without GitHub; 12 Dependabot pull requests were open (4 red); GitHub security settings were off; Vite had a critical advisory affecting the development server.

## 2–3. Issues found and fixed

All 19 are in [PRE_PILOT_AUDIT.md](PRE_PILOT_AUDIT.md). Fixed on branch `pre-pilot`:

| Commit | Change |
| --- | --- |
| `befcf81` | Proprietary `LICENSE`; *Our software* section in the terms; terms version draft-3 |
| `c3f9a19`, `a3f0877` | **Settings → Report a problem** for managers, technicians and customers: emailed to `SUPPORT_EMAIL`, always kept in the activity log |
| `9496ba2` | Test for bucket upload and backup retention |
| `c58144f` | Vite 6.4.6 (critical dev-server advisory) |
| `eebec26` | Onboarding, training, feedback and backup-evidence docs; four-week pilot plan |
| `6e53008` | Node 24 LTS in the image and CI; this audit |
| PP-19, after the audit | Payments, invoices and quotes use the company's own date, not UTC's |

## 4–6. Files, migrations, tests

- **Files changed:** `LICENSE`, `backend/legal/terms.md`, `backend/app/routes/users.py`, `backend/app/services/audit.py`, `backend/app/__init__.py`, `backend/app/i18n/sw.py`, `backend/scripts/e2e_server.py`, `backend/.env.example`, `frontend/src/components/CompanyData.tsx`, `frontend/src/components/SettingsPanel.tsx`, `frontend/src/services/api.ts`, `frontend/src/i18n/sw.ts`, `frontend/package-lock.json`, `Dockerfile`, `.github/workflows/ci.yml`, and the docs.
- **Migrations:** none added or changed (head stays `0035_assistant`). Problem reports use the existing activity log.
- **New tests:** `test_anyone_signed_in_reports_a_problem_to_support` (backend), `test_backups_go_to_the_bucket_and_old_copies_are_removed` (two cases), and the e2e test *a technician reports a problem from Settings, without GitHub* (desktop and phone).

## 7–9. Tests run and results (this environment, 23 Dec)

| Suite | Result |
| --- | --- |
| Backend, SQLite (`pytest -n 4`) | **1,476 passed, 0 failed, 1 skipped** (the Postgres-only backup test) |
| Backend, Postgres 16 (`TEST_DATABASE_URL`, no parallelism) | **1,477 passed, 0 failed, 0 skipped** in 14 min 46 s, on the code at `a3f0877`. The payment-date fix came later (PP-19) and has been run on SQLite only. The backup-and-restore test ran and passed |
| Coverage, backend (line + branch) | **94%**: 12,037 statements (471 not run), 3,194 branches (339 partly). Auth 99%, jobs 98%, worksheet 96%, sync 96%, two-step sign-in 99%, users 100% |
| Coverage, frontend | Not measured: the frontend has no unit tests; it's covered by the browser tests |
| TypeScript, Kiswahili check, production build | Pass |
| Playwright, Chromium desktop and phone: `settings`, `security` | 12 of 12 passed on each |
| Playwright, Chromium: `offline`, `worksheet`, `media` | Passed when run in order. `media` run alone fails by design: it depends on `boss.spec` resetting a password first |
| Firefox, WebKit, Windows, Docker | Not runnable here (only Chromium is installed; the Docker build can't reach the Python package index through this environment's proxy). CI runs all of them on the pull request |
| Backup and restore drill | Pass: [BACKUP_RESTORE_VERIFICATION.md](BACKUP_RESTORE_VERIFICATION.md) |
| `pip-audit` | 1 finding (Pillow, not reachable: PP-11) |
| `npm audit` | 0 in production dependencies; 5 moderate in build tools (PP-10) |

## 10. Security

No new vulnerabilities found in the code. The checks are in PRE_PILOT_AUDIT.md (*What was checked*) and SECURITY.md. **No outside penetration test has been done**, and no scanner has been run against a deployed copy. The Strix scan draft exists but wasn't run (it needs paid credits).

## 11. Backups

Verified on a throwaway database, not yet in production (PP-01). Photos and documents aren't in the database backups (PP-02).

## 12. Production deployment

**Not verified: there's no access to the Render account from here.** DEPLOYMENT.md has the steps and the checks to run after a deploy.

## 13. Owner actions before day 1

1. **Deploy:** Render Blueprint, `STORAGE_BACKEND=s3` with a private R2 bucket, then `APP_ENV=production` (PILOT.md steps 2 and 5).
2. **Email:** verified sending domain, `EMAIL_BACKEND=smtp`. Send yourself a real invitation.
3. **Backups:** the `BACKUP_*` secrets; run *Backup* and *Restore test* until both are green; protect the photo bucket (PP-02).
4. **Legal:** fill in the 16 placeholders; have a lawyer review; ODPC registration if required.
5. **Settings:** `SUPPORT_EMAIL`, `SECURITY_CONTACT`; GitHub secret scanning, push protection, Dependabot alerts and branch protection on `main`.
6. **Maps:** choose a tile provider whose terms cover commercial use and set `VITE_MAP_TILE_URL` (SETUP.md, *Maps*). OpenStreetMap's own server, the default, can withdraw access at any time.
7. **Phone check** (below) on at least one real Android phone.

### Phone check (real Android phone, Chrome, about 30 minutes)

Use a throwaway company on the production address. Tick each item; any failure is a blocker.

1. Sign in with two-step code; **Add to Home screen**; open from the icon.
2. My Jobs loads; open a job; turn on **airplane mode**; the job, its equipment and history still open.
3. Offline: Clock in, **Start work**, **Pause**, **Resume**, tick the checklist, add a part and a note, take two photos and a short video, write the summary, **Complete job** with a signature.
4. The top bar shows *Offline · N waiting*. **Restart the phone**; open the app; the count is the same.
5. Airplane mode off: *Syncing…* counts down to *Everything is on the server*. On a computer, the manager sees every change once (no duplicates), with the photos, video and signature.
6. Repeat step 3 on a weak signal (one bar, or a slowed hotspot); photos wait and then upload.
7. While offline, have the manager reassign the job; reconnect; the phone shows *needs attention* with the reason, and nothing done before the reassignment is lost.
8. Leave the phone signed out (or wait for the session to expire) with changes waiting; sign in; they send.

## 14. Remaining limitations (acceptable for a pilot)

- No outside penetration test; no load test against production.
- Firefox invitation tests are flaky in CI (PP-14). The pilot's phones use Chrome.
- Job alerts on phones haven't been seen arriving on a real phone yet. Google accepted them and the app shows them with the page closed; check one on each pilot phone.
- Uploaded files are checked by type, not scanned for viruses.
- Kiswahili hasn't been checked by a fluent reader.
- Problem reports have no in-app status screen. Status is tracked in GitHub issues (PILOT_FEEDBACK.md).

## 15. Onboarding

[COMPANY_ONBOARDING.md](COMPANY_ONBOARDING.md), [MANAGER_TRAINING.md](MANAGER_TRAINING.md), [TECHNICIAN_TRAINING.md](TECHNICIAN_TRAINING.md), [PILOT_FEEDBACK.md](PILOT_FEEDBACK.md); the four weeks in [PILOT.md](PILOT.md).

## Dependency updates (Dependabot, reviewed 23 Dec; merged 25 Dec at the owner's request)

| PR | Update | CI | Verdict |
| --- | --- | --- | --- |
| #45 | GitHub Actions group | Green on a re-run (WebKit had failed on cancelled requests, a test problem since fixed) | **Merged** |
| #46 | npm group (fonts, idb, Playwright 1.66, types) | Firefox failed twice, on different tests each time (4, then 2) | **Hold.** Probably timing with the Firefox that Playwright 1.66 installs; not confirmed |
| #49 | `@vitejs/plugin-basic-ssl` 2.3 (development only) | Green | **Merged** |
| #52 | tzdata 2026.6 | Green | **Merged** |
| #53 | cryptography 51 | Green | **Merged** |
| #54 | gunicorn 27 | Green | **Merged.** Its one breaking change rejects unusual `Transfer-Encoding` headers, which the app doesn't use |
| #55 | sentry-sdk 3 | Green after a rebase | **Merged.** The test that strips personal data from error reports passes. Check that an error reaches Sentry after deploying |
| #48 | vite-plugin-pwa 2 | Green (offline tests pass on every browser) | **Merged.** Re-check *Add to Home screen* on the phone |
| #51 | Python group (14 packages) | Firefox invitation test failed twice | **Hold.** Merge the others first, then comment `@dependabot recreate` and see if Firefox passes |
| #44 | Node 25 | Firefox flake | **Close:** Node 25 isn't a long-term-support release. Replaced by Node 24 on `pre-pilot` |
| #47 | TypeScript 7 | Build fails | **Close** for now: the build tools don't support it yet |
| #50 | `@vitejs/plugin-react` 6 | Docker, WebKit, Windows fail | **Hold** until Vite itself is upgraded |
