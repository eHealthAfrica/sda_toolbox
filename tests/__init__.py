# Test package for the reliability backend. Run from the repo root:
#   python -m unittest discover -s tests -t . -v
import os

# The tests must never reach a real database. With the live settings in .env, the job tracker and the UUID reserve
# would otherwise use Postgres (job_tracker/pg.py): a test run would write fake jobs and reservations to the live
# tables, and importing store.py would sweep the live app's running jobs. SQLite is forced here, before any test
# module imports the app. A test that checks the backend choice sets or clears JOBS_BACKEND itself.
os.environ['JOBS_BACKEND'] = 'sqlite'
