# Deployment

How to put MechanicPro on the internet, and keep it there. The steps themselves are in [SETUP.md, Deploying](SETUP.md#deploying); this page is the order to do things in, what to check, and how to undo a deploy. The list to tick before real customers is [LAUNCH_CHECKLIST.md](LAUNCH_CHECKLIST.md).

## What runs

One Docker image (the web app and the API, served by gunicorn) on Render: the app with a disk for uploads, a Postgres database, and a daily scheduled call. `render.yaml` creates all of it. Region Frankfurt. Health check `/api/health`.

## In order

1. **Staging first.** A new blueprint starts as `APP_ENV=staging`: production's security, but email goes to the log and payments to a test checkout. Use it to try the app yourself. It is **not for real customers** (anyone can "pay" with a test card, and sign-in links are in the log).
2. **Choose a map provider** before the live site, and set `VITE_MAP_TILE_URL` (and `VITE_MAP_ATTRIBUTION`) on the app: OpenStreetMap's own server is for development and demos (SETUP.md, Maps). These are build settings: save them, then redeploy.
3. **Your domain**, with its `https` certificate (Render issues it); `APP_URL` and `CORS_ORIGINS` set to it, and the same `APP_URL` on the daily run.
4. **Email**: the provider's domain verified (SPF and DKIM), `EMAIL_FROM` on it, and `SMTP_*` set. The app refuses to start in production without them.
5. **Backups**: the `BACKUP_*` secrets on the GitHub repository, then run **Actions → Backup** and **Restore test** by hand and read the log. **Until the secrets are set both jobs finish green having done nothing**: look for the step "Back up" and check it was not skipped.
6. **Monitoring**: `SENTRY_DSN`, an uptime monitor on `/api/health`, Render's failure emails for the app and the daily run, and billing alerts everywhere ([COST_SAFETY.md](COST_SAFETY.md)).
7. **Legal text**: replace `backend/legal/privacy.md` and `terms.md` (they are placeholders) with text your lawyer has reviewed, and change their `Version:` line.
8. **Payments**, only when ready: `BILLING_PROVIDER=paystack` with test keys, then the checks in the launch checklist. The code refuses live keys until you switch live payments on on purpose.
9. `APP_ENV=production`, **Save, rebuild and deploy**, then `/api/health` and the checklist.

`SECRET_KEY` encrypts the two-step sign-in keys: never change it once people have set up their phones. Keep a copy of it, and of `JWT_SECRET_KEY`, outside Render.

## Platform owners

Nobody has access to the Platform page until you run, on the server (the Render shell), `flask make-platform-admin you@yourcompany.com` for a manager account of yours. They sign in again afterwards. `--remove` takes it away. Do this only for people you trust with every company's figures and the power to suspend one.

## What a deploy does

Every push to the default branch deploys (Render's Auto-Deploy), after CI. Migrations run first; if they fail the new version never goes live. There is a short downtime on each deploy while the disk moves (phones keep working offline through it).

## Checks after a deploy

- `/api/health` says `"status": "ok"`, `"database": "ok"` and the version you expect.
- The page's headers include `Content-Security-Policy`, `Strict-Transport-Security`, `Permissions-Policy`, `X-Frame-Options` (CI checks the first, third and `nosniff` on the container).
- Sign in as a manager; **Try the demo** works.
- **mechanicpro-daily → Trigger Run** finishes with no `failed` part.

## Rolling back

On the app's **Events**, pick an earlier deploy and **Rollback**. Migrations are written to work with the version before them, so going back one version is safe; to undo a migration itself, run `flask --app run.py db downgrade` in the service's **Shell** first. If data is damaged, restore from a backup ([INCIDENT_RESPONSE.md](INCIDENT_RESPONSE.md), Database incident).

## Never

- Run `seed.py` against the live database (it creates demo accounts with a known password; it refuses to run in production mode).
- Set `TEST_OUTBOX`, or `BILLING_PROVIDER=test`, on a site with real customers (production refuses both).
- Put a secret in a `VITE_*` setting: the web app is public.
