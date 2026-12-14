# Sign-in, roles and the sandbox

## Sign-in

Everyone signs in with a user and a password. The user is either an email address or a plain user name (3 to 64
letters, numbers, dots, dashes or underscores), and capital letters do not matter. Passwords are never stored:
only a salted scrypt hash is kept, so nobody (including an administrator or the database owner) can read one
back. A sign-in lasts 12 hours of activity (`AUTH_SESSION_HOURS`) and at most 7 days. Five wrong passwords lock
the account for 15 minutes, and the sign-in form gives the same message whether the user exists or not.

## Where accounts are kept

When the database settings (`HOST`, `PORT`, `DB`, `USER`, `PASSWORD`) are present, accounts live in the `users`
table of that Postgres database, with the sign-in sessions in `auth_sessions` and the activity log in
`auth_events`. The live app and the sandbox read the same `users` table, so they share accounts, and nothing is
lost when a container is rebuilt. Without those settings (local development, tests) the app falls back to a
SQLite file, `auth.sqlite3`. `AUTH_BACKEND=postgres` or `sqlite` forces one. The start-up log says which is in use.

The app creates any missing table when it starts, if its database user may. `scripts/auth_postgres.sql` has the
same statements to run by hand. A `users` table made by hand is left as it is; the app only adds a unique index on
`username`. `password_hash` must hold a hash in the app's format, never plain text. To set or reset a password
without typing it into SQL, run `python -m toolbox.auth.cli reset-password --username <user>` (in Docker:
`docker compose exec app python -m toolbox.auth.cli ...`). It asks for the password without showing it.

`ADMIN_USERNAME` and `ADMIN_PASSWORD` in `.env` are only used when the `users` table is empty, to create the first
administrator, who must choose a new password at first sign-in. When the table already has an administrator they
are not needed and can be left out.

## Users page

Admin > Users (administrators only) lists each person's user, role, last login and status (Active or Inactive).
Edit opens a window to change the name, user, role and status, and to reset the password, either to one the
administrator types or to a generated one that is shown once. A reset signs the person out everywhere and they
must choose their own password at next sign-in. Add user creates an account the same way. Setting someone
inactive, or changing their role, signs them out at once. The page will not let an administrator switch off their
own account or leave the app without an active administrator.

## Roles

A data analyst can use every tool and nothing under Admin. A manager can use every tool and the Reliability tab
under Admin (success rate, incidents, the report), including acknowledging and resolving incidents. An
administrator can use everything, including Users, Alerts, the job list, cache and thresholds. The rules live in
one table, `src/toolbox/auth/policy.py`, and the API enforces them; the menus only follow. A route that is not
named in that table is treated as a tool, open to every signed-in role, so a new Admin route must be added there.

Every signed-in role can raise tickets and follow their own (see `docs/TICKETS.md`). Only an administrator opens 
Admin > Tickets, so a manager sees the tools and the Reliability tab, as before.

`/docs`, `/redoc`, `/openapi.json`, `/health` and `/ready` stay public for health checks. The canary keeps
working with `CANARY_TOKEN` and gets analyst access on tool routes only.

## Sandbox

The sandbox is a second copy of the app for testing, at http://localhost:3001 (API on 8001), opened and used the
same way as the live app at 3000. Start it with `.\scripts\sandbox.ps1 up`. It has its own job history and
incidents, so its runs never count toward the live success rate, and its Slack, email and canary settings are
blank so it cannot raise a live alert. An orange strip shows at the top of every page.

It uses the same accounts as the live app, because both read the `users` table. Its sign-in sessions and activity
log are tagged `sandbox`, so a sandbox sign-in is never valid on the live app and the Users page of each shows only
its own activity. A person added on either app can sign in to both.

By default it reads the same Postgres database as the live app. To keep tests that write away from live data,
copy `sandbox.env.example` to a new file named `.env.sandbox` and point it at a copy of the database. That copy
needs its own `users` table: take it with the data, or run `scripts/auth_postgres.sql` and add an administrator.

`.\scripts\sandbox.ps1 down` stops it and keeps its data; `reset` also deletes the sandbox's own job data. Neither
touches the live app, its data or the database.
