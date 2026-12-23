# Pilot feedback

How the company reports problems and ideas, and how the owner handles them.

## For the company: Settings → Report a problem

Anyone (manager, technician or customer) opens **Settings → Report a problem** and fills in:

| Field | Example |
| --- | --- |
| Feature or page | Worksheet photos |
| How bad is it? | It stops my work / Serious, but I can work around it / Small problem / Suggestion |
| What happened | The photo stayed on "waiting" after I got signal back |
| Steps to repeat it (optional) | Took two photos offline, drove back to town |
| What you expected (optional) | The photos upload when there's signal |

The app adds who sent it, their role, the company, the date and the page. The report goes by email to the support inbox (`SUPPORT_EMAIL`), and a short copy goes into the company's activity log. Support replies by email if a screenshot would help. No GitHub account or developer tools are needed.

**Owner, before the pilot:** set `SUPPORT_EMAIL` on Render. Until it's set, reports are kept only in the company's activity log (shortened to 300 characters), where only its managers see them.

## For the owner: triage

1. **Same day:** can't sign in, records look wrong or are missing, or any sign of another company's data. Follow [INCIDENT_RESPONSE.md](INCIDENT_RESPONSE.md).
2. **Next working day:** anything that stops a job (*It stops my work*).
3. **Weekly review:** everything else, with the company's manager (30 minutes).

Track each report as a GitHub issue with the **Pilot feedback** form (Issues → New issue). It has fields for feature, role, severity, steps, expected and actual behaviour, evidence, date and status. **Leave out customer names, phone numbers and other personal details:** the repository is public. Write "customer A", and keep the original email in the support inbox.

## Status of a report

`new` → `confirmed` (reproduced) → `fixed` (merged, with a test) → `released` (deployed) → `closed` (the reporter confirmed it). Or `won't fix`, with the reason, told to the reporter.

## Weekly summary (owner)

| Week | New | Fixed | Open (blockers / serious) | Notes |
| --- | --- | --- | --- | --- |
| 1 | | | | |
| 2 | | | | |
| 3 | | | | |
| 4 | | | | |
