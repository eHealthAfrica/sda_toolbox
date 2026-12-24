# Publishing the Toolbox on ERITAS (with the live database)

ERITAS copies the repo's `master` branch into its own project and runs `docker-compose.yml`. Push the work
(`git push origin master`) before you launch: what is not on GitHub is not deployed.

## The form

| Field | Value |
|---|---|
| Compose file | `docker-compose.yml` (not `docker-compose.sandbox.yml`) |
| Website service | `frontend` on port 80 |
| Provision an ERITAS database | off: the Toolbox uses your own live database |
| VITE_API_BASE_URL (build setting) | `/api` |
| VITE_APP_ENV (build setting) | leave empty (`sandbox` would show the orange SANDBOX strip) |
| VITE_JOB_LOGS, NODE_VERSION | leave as they are |

## Settings (type them in; do not upload the local `.env`)

Your local `.env` has `HOST=db`, the local container. On ERITAS it must be the live database's address.

- `HOST`, `PORT`, `DB`, `USER`, `PASSWORD`: the live database. Set `USER` explicitly.
- `FRONTEND_API_BASE_URL`: `/api` (same value as the build setting above).
- `PUBLIC_BASE_URL`: the address people open (the ERITAS address), for the "Open in Toolbox" button in Slack.
- `ALERT_WEBHOOK_URL`, `TICKET_WEBHOOK_URL`: the Slack webhooks.
- `CANARY_TOKEN`: a long random string; use the same one where the canary runs.
- `MAX_UPLOAD_MB`, `SLO_TARGET`: as locally.
- `ASANA_TOKEN`, `ASANA_FIXES_TASK`, `ASANA_FEATURES_TASK` (and the other `ASANA_*`): only if tickets should go to Asana.
- Leave `ADMIN_*` empty (the live `users` table already has an administrator) and do not set `AUTH_ENABLED=0`.
- `CORS_ALLOW_ORIGINS` is not needed while the browser only talks to the frontend address.

## After the first start

1. The app log should say `auth: accounts are kept in postgres <live host>/<db> (table users)` and `N account(s) found`.
2. Sign in. If it refuses, set a correct hash from a shell on the app:
   `python -m toolbox.auth.cli reset-password --username <user>`.
3. Point the canary at the new address with the same `CANARY_TOKEN`: `python scripts/canary.py --base-url https://<eritas address>/api`
   (or `CANARY_BASE_URL` in its `.env`), then run it once. The `/api` ending matters: that is where the app sits.
4. Check Admin > Reliability shows jobs after a first run, and that a test ticket reaches Slack. The page starts
   empty: the hosted app begins with no jobs and no incidents, so the success rate is based only on runs from now on.
   The log line `job tracker: history is kept in postgres <host>/<db> (env live)` confirms where it is stored.

## Check with ERITAS

- Volumes are no longer needed for job history, incidents or the UUID reserve: they are in Postgres (see
  `docs/JOBS_IN_POSTGRES.md`), so a redeploy keeps them. `/app/src/toolbox/logs` only holds ordinary log files, so
  losing it on a redeploy is harmless.
- The longest time a single request may take. Target Area runs about 3 minutes.
- The database must accept connections from ERITAS's outgoing address (firewall / allow-list), and SSL if it requires it.
- The database user must be allowed to create tables on first start, or run `scripts/auth_postgres.sql` once.
  It also needs `SELECT, INSERT, UPDATE, DELETE` on `jobs`, `incidents`, `alerts_sent` and `uuid_reserve`, and
  `USAGE, SELECT` on the sequence `alerts_sent_id_seq`.
