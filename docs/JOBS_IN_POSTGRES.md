# Job history, incidents and the UUID reserve in Postgres

On the hosted app these four tables live in the same Postgres database as the accounts and tickets, so a redeploy
loses nothing and no volume is needed.

| Table | Holds |
|---|---|
| `jobs` | one row per tool run: tool, status, duration, who ran it, warnings |
| `incidents` | one row per open or resolved incident, with owner, notes and resolution |
| `alerts_sent` | which alerts were sent, so an alert is not repeated after a restart |
| `uuid_reserve` | the UUIDs the UUID tools have already reported as available |
| `job_instances` | one row per running app process, refreshed every 30 s, so a copy of the app can tell whose runs are abandoned |

The tables are created when the app starts, if the database user may create tables. Otherwise run
`create_toolbox_tables.sql` once. Every table has an `env` column ('live' or 'sandbox', from `APP_ENV`), and every
query filters on it, so two copies of the app can share one database without mixing their history.

## Starting empty

The hosted app begins with no jobs and no incidents. Nothing is copied from the old SQLite files. The Reliability
page, the success rate and the reports count only runs from the move onward. Before the move, the old figures
stay in the local `jobs.sqlite3` if anyone needs them.

## The UUID reserve is the one exception to think about

The reserve is a register, not a history. If it starts empty, a UUID reserved before the move but not yet added to
the MLoS could be reported available a second time. If any such UUIDs may be outstanding, import the old register
once:

```
docker cp sda-toolbox-api:/app/src/toolbox/data/uuid_cache.db ./uuid_cache.db
python scripts/import_uuid_reserve.py --sqlite ./uuid_cache.db            # dry run: reads, writes nothing
python scripts/import_uuid_reserve.py --sqlite ./uuid_cache.db --apply    # writes
```

The script only reads the SQLite file and only inserts. A UUID already in Postgres is left alone, so it is safe to
run twice. It imports no jobs and no incidents.

## Which database is used

| Setting | Effect |
|---|---|
| nothing set, database settings (`HOST`, `PORT`, `DB`, `USER`, `PASSWORD`) present | Postgres |
| `JOBS_BACKEND=sqlite` | SQLite, always |
| `JOBS_BACKEND=postgres` | Postgres, always |
| `JOBS_DB_PATH` set (jobs) or `UUID_CACHE_DB_PATH` set (reserve) | SQLite at that path |
| no database settings | SQLite, for local work and tests |

`APP_ENV` is 'live' unless set. **If your own computer's `.env` holds the live database settings, running the app
locally writes to the live tables as 'live'.** Set `APP_ENV=sandbox` or `JOBS_BACKEND=sqlite` for local work.

## The sandbox

`docker-compose.sandbox.yml` sets `JOBS_BACKEND=sqlite` and `AUTH_BACKEND=sqlite`. The sandbox keeps its jobs,
incidents, alert state, UUID reserve and accounts in SQLite files on its own volume, whatever `.env` says. Nothing
the sandbox does can reach the live tables for those.

## What to expect

- A small delay on each run: the record is written to a remote database, not a local file. A failure to write a
  job record never stops a tool run.
- The app keeps up to `JOBS_DB_POOL` (default 4) connections. If the database is unreachable at start-up, the app
  still starts and retries until it can create or find the tables.
- Jobs left 'active' by a process that is gone are marked failed ('interrupted'). Each process stamps the jobs it
  starts with its own id and refreshes its row in `job_instances` every `JOBS_HEARTBEAT_SECONDS` (30). A job is only
  swept once its process has not refreshed for `JOBS_INSTANCE_STALE_SECONDS` (300), or shut down cleanly; never a
  job of a copy that is still running, so two replicas or a rolling redeploy keep each other's work. The sweep runs
  at start-up and on every heartbeat, so the survivors clean up after a crashed copy. Only the same `env` is
  touched. Jobs recorded before instance tracking (no instance id) are swept at start-up if they started before
  this process, as before. A run swept by mistake still ends with its real result: finishing overwrites the row.
