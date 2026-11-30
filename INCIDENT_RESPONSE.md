# Incident response

What to do first, for each kind of trouble. Do the containing step before the investigating one. **Write down what you did and when**; the app's activity log (**Activity**, managers only) and Render's logs are the record. Steps that need a provider's dashboard are marked **(owner)**: no one else can take them.

## A secret leaked (an API key, an SMTP or bucket password)

1. **(owner)** Revoke it at the provider, and make a new one. 2. Put the new one in Render's settings and redeploy. 3. Look at the provider's usage and bill for what happened since it leaked. 4. Find how it leaked (a commit, a log, a screenshot) and close that. `git log -S<start of the key>` finds it in history; a secret in history stays leaked even after a commit removes it, so revoking is the fix, not deleting.

## The database password, or `SECRET_KEY`, leaked

- **Database password (owner):** rotate it in Render's database page, update the app's connection, redeploy. Check the activity log for exports (`data_exported`) and sign-ins you don't recognise.
- **`SECRET_KEY`:** it encrypts the two-step sign-in keys, so changing it signs everyone out of two-step and they must set it up again. Do it if it leaked: it is the lesser harm. Tell people why.
- **`JWT_SECRET_KEY`:** changing it ends every session at once (everyone signs in again). Do it if it leaked.

## GitHub compromised

**(owner)** Change the password, revoke other sessions, personal access tokens and deploy keys, check the account's recent activity and the repository's collaborators and Actions secrets (change them all). Review the last commits and any workflow changes. Turn on two-factor authentication if it wasn't. Render's connection to GitHub: reconnect it.

## A manager's or other account is compromised

In the app: remove the person (**Technicians** or **Customers**; their sessions end), or have a manager reset their sign-in (**two-step reset**) and password; review the activity log for what they did (`sign_in`, `sign_in_failed`, `account_locked`, exports, deletions). A company owner's account: change its password and two-step keys first, then everything else. Deleted records are not restored from the log: use a backup.

## Suspicious traffic or abuse

Look at Render's request log for the address and path. The sign-in, sign-up, reset, email, demo, export, feedback, routing and API paths are rate limited; repeated `429` means a limit is working. To tighten: lower the matching `*_RATE_LIMIT` setting and redeploy. To stop a runaway cost, use the switches in [COST_SAFETY.md](COST_SAFETY.md): `SMS_BACKEND=log`, remove `ROUTING_API_KEY`, `BILLING_PROVIDER=none`, revoke the SMTP or bucket key. **(owner)** To stop everything: suspend the service in Render.

## An unexpected bill

Find which provider (Render, bucket, email, SMS, routing, payments, Sentry), switch that one off with the lines in [COST_SAFETY.md](COST_SAFETY.md), then read its usage page for the cause. Ask the provider about a one-time credit if it was abuse.

## Payment fraud or a wrong charge

**(owner)** In the Paystack dashboard: look at the transaction, refund or block as needed. In the app: a company's plan can be cancelled by its manager (**Billing**), and the activity log shows `plan_paid`, `plan_changed`, `plan_cancelled`. Live payments are not switched on yet; test payments move no money.

## Database incident

If data is wrong or gone: stop writes if it is still happening (suspend the app), then restore. **Backups run only once their secrets are set** ([DEPLOYMENT.md](DEPLOYMENT.md), step 5): restore the newest into a **scratch** database first (`backend/scripts/restore_check.py` does this and checks it), open the app against it, and only then decide what to do with the live one. Render's own database backups are a second copy **(owner)**. Never restore over the live database without a scratch check.

## A malicious or broken dependency

Pin the last good version in `backend/requirements.txt` or `frontend/package-lock.json` (`npm ci` installs exactly the lockfile), run the tests, redeploy. Check for known problems with `pip-audit -r backend/requirements.txt` and `npm audit --omit=dev` (both were clean on the day of the last review). A package that ran in CI may have seen the repository's code but not its secrets: CI jobs run without secrets, and only the scheduled backup jobs have any.

## Rolling back a bad deploy

Render's **Events → Rollback**; migrations are written to work with the version before them. See [DEPLOYMENT.md](DEPLOYMENT.md).

## After any incident

Fix the cause, add a test if code was at fault, and note what happened and when in an issue. If a person's data was exposed, the law may require telling them and the Office of the Data Protection Commissioner within a set time: ask your lawyer in advance who to call.
