# Drill checklists (STAGING only)

Status: **NOT RUN.** For DevOps to run on **staging**. Do not run any step on production. Fill in the sign-off lines yourself; engineering has not run these.

## Drill 1: backup, restore and reconciliation
Preconditions: a staging database backup taken for this drill; the restore target is a separate, empty staging database; no production credentials in the shell.
1. Record the row counts of: invoices, payments, journal entries, stripe_events, tax quotes.
2. Take the backup (note the time and tool).
3. Restore into the empty staging database.
4. Point a staging backend at the restored database and start it. Confirm `alembic heads` shows exactly one head and the app starts.
5. Compare row counts with step 1. Any difference is a failure; stop and record it.
6. Run a reconciliation run from Super Admin. Expected: same exceptions as before the backup, no new ones.
7. Open Operations health. Expected: no scope firing that was not firing before.
8. Issue nothing new during the drill.
Sign-off: run by ____ date ____ result ____ evidence path ____

## Drill 2: rollback
Preconditions: the previous release image and the current one both available on staging; database changes in the release are additive.
1. Note the current release id and `alembic heads`.
2. Deploy the previous image to staging without running any downgrade.
3. Confirm the app starts and the health endpoint is green.
4. Confirm quoting and a draft invoice still work (staging tenant).
5. Redeploy the current image. Confirm one head and a green health endpoint.
6. If any step needs a database downgrade, stop and record it as a finding; do not improvise one.
Sign-off: run by ____ date ____ result ____ evidence path ____

## Drill 3: kill switch
1. On staging, take a staging scope to LIVE with a test tenant, issue one invoice.
2. Suspend the scope. Expected: a new quote is refused with CERT_HELD; a credit note, debit note, void and refund on the issued invoice still work.
3. Resume. Expected: a new quote succeeds; the earlier invoice number is unchanged and is not reused.
Sign-off: run by ____ date ____ result ____ evidence path ____
