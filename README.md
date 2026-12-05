# **SDA Toolbox**

The SDA Toolbox is a web application that automates the routine data work of the State Data Analysts (SDA) at eHealth Africa. It supports the analysts of the Emergency Operations Centre (EOC) through the whole life of a vaccination campaign: keeping the master list of settlements clean, preparing the campaign, tracking field teams by GPS, and reporting what was reached.

An analyst opens a tool in the browser, uploads a file (a master list, a daily implementation plan, a set of GPS tracks), and gets back checked, cleaned, mapped or charted results that can be viewed on screen and downloaded. Work that used to be done by hand in spreadsheets and GIS software, and varied from analyst to analyst, is done the same way every time.

## What problem does it solve?

Campaign decisions rest on two things: knowing where every settlement is (the **Master List of Settlements**, MLoS) and knowing which of them the teams actually reached. Both are slow and error-prone to produce by hand across many states, and a small mistake (a misspelled ward, a duplicated settlement, a team code typed wrongly) can send a team to the wrong place or hide a missed area. The Toolbox turns each of those tasks into a repeatable tool with built-in checks, so analysts spend their time judging the results instead of producing them.

## How it fits a campaign

| Stage | What the analyst needs to do | Tools |
| --- | --- | --- |
| **Prepare the master list** | Clean, check and update the MLoS | MLoS: Standardize / Fixer / Update, QC & Validation, Duplicate Checker, Coordinate Review |
| **Prepare the campaign** | Build the target areas that tracking is measured against and keep the settlement checkout current | Campaign: Target Area Generator, Target Area · Buffer, Checkout Update |
| **Plan the field work** | Turn digitized micro plans into daily plans and a printable page per team | Microplan: Combine DMP Files, Expand Daily Plan, Standardize DIP, Validate DIP, DIP + Map Merger, DIP Generator |
| **Track the campaign** | Measure which planned settlements were visited, and by which teams | Compiler: Tracks. Tracking: Gridded H2H Tracking, REACH Analysis, Team & Device Tracking, Contact Analysis |
| **Report** | Summarise visitation for a day, to date, or after the campaign | Reporting: Daily Report, Post Implementation Report |
| **Look up identifiers** | Check or create settlement UUIDs without clashes | Data Access: UUID Checker, UUID Generator |

## The tools

**MLoS** (the master list of settlements)
- **QC & Validation**: spatial checks (is the point in its ward, inside a settlement extent, too close to another one) and attribute checks (blank or inconsistent entries, duplicated unique codes). Every record comes back with flag columns saying what is wrong.
- **Duplicate Checker**: finds settlements in the same ward that are probably the same place spelled differently, so an analyst can decide on each pair.
- **Coordinate Review**: compares a settlement's coordinate with other data sources and GPS tracks to help judge whether it should be kept.
- **Standardize / Fixer / Update**: rewrites names consistently, corrects specific problems, and merges validated LGA data into the master list, with a before and after comparison.

**Tracking**
- **Gridded H2H Tracking**: measures house-to-house coverage for a campaign day from GPS tracks and gridded target areas.
- **REACH Analysis**: triangulates visitation across several data sources (for example form submissions and GPS tracks).
- **Team & Device Tracking**: shows which teams and devices reported each day, who missed days, and invalid or shared team codes.
- **Contact Analysis**: compares a baseline settlement list with earlier rounds to show how often and how recently each settlement was contacted.

**Campaign**
- **Target Area Generator**: builds the voronoi and gridded target areas for each settlement in the master list.
- **Target Area · Buffer**: builds the same from a planned list by drawing a buffer around each point, for RES/RIC and nomadic activities.
- **Checkout Update**: brings a versioned SpatiaLite checkout up to date with a new MLoS and returns the updated database with the settlement table as CSV.

**Compiler**
- **Tracks**: combines many GPS track files into one GeoPackage, optionally clipped to chosen states.
- **Disaggregate MLoS**: splits a master list into one Excel sheet per state, LGA or ward for field teams to fill in.
- **Combine LGA Data**: merges per-LGA validation datasets into one, with names corrected to the official spelling.

**Microplan**
- **Combine DMP Files**: merges digitized microplan ward files into one settlement list and one special-places list.
- **Expand Daily Plan**: adds a column per activity day so a plan can be read day by day.
- **Standardize DIP**: writes activity days and team codes in one consistent format and lists what could not be read.
- **Validate DIP**: cross-checks a Daily Implementation Plan against the ward's allocated field teams.
- **DIP + Map Merger**: interleaves each team's plan page with its catchment-map page into one book per LGA.
- **DIP Generator**: produces one print-ready PDF per field team, state by state, from a compiled plan.

**Reporting**
- **Daily Report**: charts and LGA breakdowns of visitation for one campaign day or cumulative to date.
- **Post Implementation Report**: per-LGA and ward-level charts once the campaign is complete.

**Data Access**
- **UUID Checker** and **UUID Generator**: check whether settlement UUIDs are taken, and generate new ones that are reserved so two people never get the same one.

Each tool has a step-by-step page in the app's built-in **Documentation** (the book icon in the top bar): what it does, what the input must look like, what it returns, and which database tables it reads.

## Built to be relied on

The Toolbox is shared by many analysts during live campaigns, so it watches itself:

- **Job history.** Every tool run is recorded, so the app can show what is active, completed or failed, and a failed run keeps its error for diagnosis.
- **Reliability tracking.** The Admin page reports the success rate against a 95% target, time to fix, failures by tool and cause, and the most common crash causes. A downloadable Reliability Report (a short PDF deck) compares the last 7, 30 or 90 days with the same number of days before, to show progress.
- **Alerts and runbooks.** High failure rates, stuck jobs and failed canary checks are posted to a Slack channel through an incoming webhook, and each alert points to a short runbook in [`docs/runbooks`](docs/runbooks/README.md).
- **Data checks.** Before a tool analyses a file it checks the data. Input that would give a wrong answer is refused with a plain explanation of what to fix, and milder problems come back as a warning beside the result.
- **Canary.** A scheduled scripted run of the main tools against known test data catches breakage before an analyst does.
- **Upload limits and clean-up.** Oversized uploads are refused with a readable message, and temporary files are cleaned up.

Access: there is no sign-in yet, so everyone currently sees the Admin page. When login and roles ship, only admins will.

## How it is built

- **Backend** (`src/toolbox`): a FastAPI application. One route per tool; the analysis runs on the server with pandas, GeoPandas and Shapely, reading settlement boundaries, grids and building data from an existing PostgreSQL/PostGIS database.
- **Frontend** (`src/frontend`): a React and TypeScript application (Vite). Results are unpacked and charted in the browser (tables, Leaflet maps, Plotly and Recharts charts) and can be downloaded.
- **Delivery**: two Docker images (the API and an nginx-served frontend) started together with Docker Compose.

## Getting Started
### Prerequisites
- Docker
- Git
- [uv](https://docs.astral.sh/uv/) (to run the backend or tests outside Docker)
- Node.js (only to run the frontend outside Docker)

### Installation
1. Clone the repository
```bash
    git clone <repository-url>
```

2. Navigate to the repo and create the environment file
```bash
    cd path/to/local/repo
    ./scripts/secrets.sh
 ```

The values in `.env` are credentials for an existing database, so they cannot be
generated: the script creates the file and lists what is still to fill in. The stack
starts without them; database features stay inert until they are set.

3. Set up your virtual environment
```bash
    uv sync
```

4. Build the docker image and start the services
```bash
    docker compose up --build
```

Then open the app at <http://localhost:3000>. The API is at <http://localhost:8000>, and its interactive reference is at <http://localhost:8000/docs>.

The frontend bakes the API address into its build. For a deployment other than your own machine, set `FRONTEND_API_BASE_URL` in `.env` to the backend's public URL and run `docker compose build frontend`. To work on the frontend with hot reload, run `npm install` and `npm run dev` in `src/frontend` (see its README).

### Configuration
Set these in `.env` for a local run (see `.env.example` for the full, commented list). On a hosting platform that deploys from `docker-compose.yml`, set the same names in the platform's environment variable screen instead; `docker-compose.yml` passes them to the app by name, and `docker-compose.override.yml` reads `.env` for local runs only.

| Variable | What it does |
| --- | --- |
| `HOST`, `PORT`, `DB`, `USER`, `PASSWORD` | Connection to the settlements PostgreSQL/PostGIS database |
| `ALERT_WEBHOOK_URL` | Slack incoming webhook for alerts (the notifier stays idle without it) |
| `SLO_TARGET` | The success-rate target the reliability numbers are measured against (default 0.95) |
| `MAX_UPLOAD_MB` | Largest upload accepted, when the upload limit is switched on |
| `CORS_ALLOW_ORIGINS` | Extra browser origins allowed to call the API |
| `FRONTEND_API_BASE_URL` | API address built into the frontend image |

### Running the tests
```bash
    uv run pytest
```

## Project Structure
- `src\frontend`: React Application
- `src\toolbox`: FastAPI Application
- `src\toolbox\job_tracker`: job history, reliability statistics, incidents, alerts and the Reliability Report
- `scripts`: environment setup and the weekly canary run
- `docs\runbooks`: step-by-step guides for the failures the alerts report
- `tests`: automated tests

**Authors**
---------------------------------------------------------------
Name: <b>Enyinnaya Richard Nwaiwu<b> (Lead Developer)<br>
Name: <b>Muhammad Abubakar Mbawaya<b> (Developer)
