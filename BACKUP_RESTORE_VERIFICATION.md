# Backup and restore: what was verified

How backups work is in [SETUP.md](SETUP.md) (*Backups*); recovery steps are in [INCIDENT_RESPONSE.md](INCIDENT_RESPONSE.md). This file records what has actually been tested, and what hasn't.

## Status on 23 December 2026

| Item | Status | Evidence |
| --- | --- | --- |
| Backups are made with `pg_dump` and restore into a separate database | **Verified** | Drill below; `test_a_backup_restores_into_a_scratch_database` passed on Postgres 16 |
| The restored database is complete | **Verified** | All 60 tables have the same row counts in the original and the copy |
| The app works on the restored copy | **Verified** | Sign-in (password and two-step code) and the jobs list (8 jobs) on the copy |
| A restore never touches the live database | **Verified** | `restore_check.py` refuses when `RESTORE_DATABASE_URL` is the live database |
| Upload to the bucket; copies older than `BACKUP_KEEP_DAYS` (30) are deleted; the newest copy and other files are kept | **Verified with a simulated bucket** | `test_backups_go_to_the_bucket_and_old_copies_are_removed` (moto) |
| Scheduled backups | Configured, **not working yet** | `.github/workflows/backup.yml` runs daily at 03:15 Nairobi time; restore test Sundays 06:00 |
| Failure alerts | **Verified** | The backup run failed on 21, 22 and 23 December because its secrets aren't set; GitHub marks each run failed and, for scheduled runs, emails the account that last changed the workflow's schedule (check that it reaches you: GitHub → Settings → Notifications → Actions) |
| Production backups and storage | **BLOCKED: owner** | `BACKUP_DATABASE_URL` and `BACKUP_BUCKET` (plus the bucket keys) are not set in GitHub → Settings → Secrets and variables → Actions. Steps: SETUP.md, *Backups* |
| Encryption | Provider-side only | Copies travel over TLS and Cloudflare R2, B2 and S3 encrypt stored files. The app doesn't encrypt the file itself: anyone with the bucket keys can read the copies, so keep those keys apart from the photo bucket's |
| Photos, videos and documents | **Verified with a simulated bucket; off until the owner sets the secrets** | Copied nightly once uploads are in a bucket and the `PHOTOS_*` secrets are set (SETUP.md, *Backups*): `test_photos_are_copied_to_the_backup_bucket_and_deleted_ones_set_aside` (moto). While uploads are on Render's disk, only Render's daily disk snapshots cover them |

## The drill (23 December 2026, throwaway Postgres 16 in Docker; no real data)

1. Created two empty databases, `mp_drill_src` and `mp_drill_restore`.
2. Migrated `mp_drill_src` to the latest migration and loaded the demo company: 3 customers with 4 sites, 3 technicians, 6 machines, 8 jobs with worksheets and history, reviews, notifications.
3. `python scripts/backup.py` wrote `mechanicpro-20261223-165920.dump` (326,417 bytes; SHA-256 `e57450ce…77bd5f`).
4. `python scripts/restore_check.py` into `mp_drill_restore`: *"Restore test passed: the backup restores, its schema is current and every table is there."* It printed each table's rows, the newest job and the newest payment.
5. The same script pointed at the source: refused (*"RESTORE_DATABASE_URL is the live database"*).
6. Row counts of all 60 tables compared between the two databases: identical.
7. The app, started on the restored database: signed in as the demo manager (password and two-step code) → `200`; `/api/jobs` → `200` with 8 jobs.
8. Both databases dropped.

## After the owner sets the secrets

1. GitHub → **Actions → Backup → Run workflow**. It must go green and name the uploaded file.
2. **Actions → Restore test → Run workflow**. It must go green and print the table counts. Compare a few with the live app.
3. Write the date and result here.
