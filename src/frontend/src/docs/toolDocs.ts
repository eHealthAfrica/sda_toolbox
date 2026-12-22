import type { AppView } from '../components/layout/navConfig'

// The in-app documentation: one entry per tool, one per module, and a reference of the database tables the
// tools read. Names and icons come from navConfig.tsx (the sidebar's own data), so only the words live here.
//
// Where the facts come from (so a change to a tool is easy to carry over): the "tables" of each tool are the
// database tables its backend route reads (src/toolbox/configs/config.yaml DATASETS + the few literal names such
// as 'wards', 'grids' and 'team_code'); inputs and outputs are the route's parameters and the page's form.
// A tool added to the sidebar without an entry here still shows in the index, with a note that it has no
// documentation yet, so this file can never hide a tool.

export interface DocTable {
  id: string
  /** The table or view name in the database. */
  name: string
  /** Where the name is set: a key under DATASETS in configs/config.yaml, or written in the code. */
  source: string
  kind: string
  holds: string
  /** The columns the toolbox filters or joins on, so a table can be checked quickly. */
  columns: string
}

export interface DocInput {
  name: string
  required: boolean
  detail: string
}

export interface ToolDoc {
  view: AppView
  module: string
  endpoint: string
  /** One paragraph: what the tool does and when to reach for it. */
  what: string
  /** What must be true of the files before running (columns, file shape). Database tables are listed apart. */
  before: string[]
  steps: string[]
  inputs: DocInput[]
  outputs: string[]
  /** Database tables the tool reads; `why` says what it is used for. Empty when the tool reads none. */
  tables: { id: string; why: string }[]
  notes: string[]
}

export interface ModuleDoc {
  label: string
  overview: string
  workflow: string
}

// ---------------------------------------------------------------------------------------------------------
// Database tables
// ---------------------------------------------------------------------------------------------------------

export const DB_CONNECTION = {
  summary:
    'The tables below live in one PostgreSQL database with the PostGIS extension. The backend connects with five ' +
    'environment variables: HOST, PORT, DB, USER and PASSWORD. They are read from a .env file next to the backend ' +
    'when one exists, or from the container’s environment otherwise (see scripts/secrets.sh). If any of the five ' +
    'is missing, every tool that needs a table stops with “Missing DB Connection details” and names what is missing.',
  naming:
    'Most table names are set under DATASETS in src/toolbox/configs/config.yaml, so a table that is renamed in the ' +
    'database only needs that one file changed. The exceptions, whose names are written in the code, are wards, ' +
    'grids and team_code. A tool never writes to these tables; they are read-only reference data.',
  local:
    'Two small local stores need no setup. The backend creates them on first use: the UUID reservations ' +
    '(data/uuid_cache.db, used by the UUID tools) and the job history behind Admin.',
}

export const DB_TABLES: DocTable[] = [
  {
    id: 'states',
    name: 'states',
    source: 'config.yaml (DATASETS.state_boundary)',
    kind: 'PostGIS table (polygons)',
    holds: 'State boundaries, used to clip GPS tracks to the states of a campaign.',
    columns: 'statename, geometry',
  },
  {
    id: 'lgas',
    name: 'lgas',
    source: 'config.yaml (DATASETS.lga_boundary)',
    kind: 'Table',
    holds: 'The list of LGAs of each state, used to match the LGA names typed into a tool.',
    columns: 'statecode, the LGA name column',
  },
  {
    id: 'wards',
    name: 'wards',
    source: 'config.yaml (DATASETS.ward_boundary), and also written in the code',
    kind: 'PostGIS table (polygons)',
    holds:
      'Ward boundaries with their state, LGA and ward names and codes. It is the reference for “which ward is this ' +
      'point in” and for the correct spelling of administrative names.',
    columns: 'statename, statecode, lganame, wardname, geometry',
  },
  {
    id: 'settlement_extent',
    name: 'settlement_extent',
    source: 'config.yaml (DATASETS.grid_3_extent)',
    kind: 'PostGIS table (polygons)',
    holds: 'The GRID3 settlement extents: the footprint of built-up land that a settlement point should fall in.',
    columns: 'statename, geometry',
  },
  {
    id: 'ta',
    name: 'ta',
    source: 'config.yaml (DATASETS.settlement_extent)',
    kind: 'PostGIS table (polygons)',
    holds: 'The voronoi target-area extent of each settlement, which the gridded tracking tool counts tracks against.',
    columns: 'state_name, eha_guid, geometry',
  },
  {
    id: 'gridded_ta',
    name: 'gridded_ta',
    source: 'config.yaml (DATASETS.gridded_settlement_extent)',
    kind: 'PostGIS table (polygons)',
    holds: 'The grid cells of each settlement’s target area, which the gridded tracking tool marks as visited.',
    columns: 'state_name, eha_guid, geometry',
  },
  {
    id: 'grids',
    name: 'grids',
    source: 'written in the code',
    kind: 'PostGIS table (polygons)',
    holds: 'The base grid that the Target Area Generator cuts into gridded target areas.',
    columns: 'statename, geometry',
  },
  {
    id: 'obuildings_fp',
    name: 'obuildings_fp',
    source: 'config.yaml (DATASETS.obuildings)',
    kind: 'PostGIS table (polygons)',
    holds: 'Building footprints, which the Target Area Generator uses to shape each settlement’s area.',
    columns: 'statename, geometry',
  },
  {
    id: 'osm',
    name: 'osm',
    source: 'config.yaml (DATASETS.osm)',
    kind: 'PostGIS table (points)',
    holds: 'Named OpenStreetMap places, used as one more source when reviewing a settlement’s coordinate.',
    columns: 'name, geometry (needs a spatial index for speed)',
  },
  {
    id: 'mlos',
    name: 'mlos',
    source: 'config.yaml (DATASETS.settlements)',
    kind: 'Table',
    holds: 'The Master List of Settlements as loaded in the database. A UUID is “in the MLoS” when it is here.',
    columns: 'eha_guid',
  },
  {
    id: 'team_code',
    name: 'team_code',
    source: 'written in the code',
    kind: 'Table',
    holds: 'Which state, LGA and ward each admin code in a team code belongs to.',
    columns: 'statename, lganame, wardname, concat',
  },
  {
    id: 'checkout_views',
    name: 'master_list_settlement_update_view and mlos_takeoffpoint_view',
    source: 'config.yaml (DATASETS.db_settlements and DATASETS.db_takeoff_points)',
    kind: 'Views inside the uploaded checkout file',
    holds:
      'Not in PostgreSQL: these two views are read from the SpatiaLite checkout file you upload to Checkout Update. ' +
      'The checkout must contain both, with these names.',
    columns: 'eha_guid, settlementarea_globalid, the takeoff point code columns',
  },
]

// ---------------------------------------------------------------------------------------------------------
// Modules
// ---------------------------------------------------------------------------------------------------------

export const GENERAL_DOC = {
  title: 'Before you begin',
  points: [
    'Every tool works the same way: choose the file(s), set the options, press the run button, wait, then read the result on the page and download it. Nothing you upload is kept after the run.',
    'A run is a job. It appears under Recent activity (the bell) with its status, and Admin → Jobs keeps the history. While a tool is running you can move to another page; the page keeps its state when you come back.',
    'Files are checked as they are read. A problem that stops the run is explained in plain words with what to fix. A problem that does not stop it (for example a share of rows with no coordinates) is shown as a warning beside the result.',
    'Most tools accept .csv, .xlsx and .xls for lists. Where a tool also takes spatial files, the accepted types are listed under that tool’s inputs. Uploads larger than the server limit (200 MB unless it was changed) are refused before the run starts.',
    'Only some tools need the database. Each tool below says which tables it reads, and the table reference lists what each table must contain.',
  ],
}

export const MODULE_DOCS: ModuleDoc[] = [
  {
    label: 'MLoS',
    overview:
      'The Master List of Settlements is the register of every settlement the programme knows about. These tools check it, tidy it, find duplicates, judge coordinates and merge validated changes back in.',
    workflow:
      'Standardize first so names are written consistently, then QC & Validation to see what is wrong, then Duplicate Checker and Coordinate Review for the harder judgments, and Fixer or Update to apply the corrections. Re-run QC to confirm.',
  },
  {
    label: 'Tracking',
    overview:
      'Tools that turn GPS tracks into coverage: which settlements were visited, by which teams and devices, and how that compares with the plan.',
    workflow:
      'Compile and clip tracks first (Compiler → Tracks), then run Gridded H2H Tracking for each campaign day, Team & Device Tracking for the teams, and REACH Analysis to compare visitation across data sources.',
  },
  {
    label: 'Campaign',
    overview:
      'Preparing a campaign: the target areas that settlements are tracked against, and keeping the settlement checkout up to date with the latest MLoS.',
    workflow:
      'Generate the target area from the MLoS (or from a planned list with the buffer variant) before the campaign, so Tracking has something to measure against. Run Checkout Update whenever a new MLoS version is ready.',
  },
  {
    label: 'Compiler',
    overview:
      'Tools that combine many files into one, or split one into many: GPS tracks into a GeoPackage, per-LGA validation data into one dataset, a master list into one Excel sheet per state, LGA or ward.',
    workflow:
      'Use Tracks before any Tracking tool, Combine LGA Data before updating the MLoS with validation results, and Disaggregate when field teams need their own sheet to fill in.',
  },
  {
    label: 'Microplan',
    overview:
      'Digitized micro plans and Daily Implementation Plans (DIPs): from combining ward files, through standardizing and checking them, to print-ready pages per team.',
    workflow:
      'Combine DMP Files, then Standardize DIP, Expand Daily Plan, and Validate DIP against the team allocation. DIP + Map Merger and DIP Generator produce the printable output.',
  },
  {
    label: 'Reporting',
    overview: 'Charts and summaries of visitation for a single campaign day, cumulative to date, or after the campaign.',
    workflow:
      'Run the Daily Report during the campaign from the tracking result, and the Post Implementation Report when the campaign is complete.',
  },
  {
    label: 'Data Access',
    overview:
      'Direct lookups against the settlements database: checking whether a settlement UUID is already taken, and generating new ones that are not.',
    workflow:
      'Generate UUIDs for new settlements, or check ones you already have. UUIDs that are given out are reserved, so two people never get the same one.',
  },
]

// ---------------------------------------------------------------------------------------------------------
// Tools
// ---------------------------------------------------------------------------------------------------------

const SETTLEMENT_FILE_TYPES = '.csv, .xlsx, .xls, .gpkg, .sqlite, .kml, .kmz'
const TRACK_FILE_TYPES = '.gpkg, .csv, .sqlite, .kml, .kmz or a .zip of them'

export const TOOL_DOCS: ToolDoc[] = [
  // ---------------------------------------------------------------------------------------------- MLoS
  {
    view: 'mlos-qc',
    module: 'MLoS',
    endpoint: 'POST /qc/validation',
    what:
      'Runs the full quality check on a master list: spatial checks (is the point in its ward, inside a settlement extent, too close to another settlement) and attribute checks (blank or inconsistent entries, duplicated unique codes, numbers that do not add up). Every record comes back with flag columns saying what, if anything, is wrong with it.',
    before: [
      'The file needs a State column and latitude / longitude columns. Without them the run stops and says so.',
      'A unique-code column (for example eha_guid) is detected automatically. If there is none, one is built from the administrative names for the run.',
    ],
    steps: [
      'Choose the settlement list.',
      'Tick “Deep duplicate search” only when you want the slower fuzzy search for near-identical names.',
      'Press run and wait. A large list can take several minutes.',
      'Read the summary cards and charts for the overall picture, filter the settlement list to the flagged rows, and download the checked CSV.',
    ],
    inputs: [
      { name: 'Settlement list (MLoS file)', required: true, detail: `${SETTLEMENT_FILE_TYPES}.` },
      { name: 'Deep duplicate search', required: false, detail: 'Also searches for duplicate unique attributes by fuzzy matching. Off by default; slower.' },
    ],
    outputs: [
      'A CSV of the same records with the QC flag columns and a “Total Flagged” count, named after your file (…_QC_<date>.csv).',
      'On the page: summary cards, flag breakdown charts by state and LGA, and the flagged settlement list.',
    ],
    tables: [
      { id: 'wards', why: 'Checks that each point lies inside the ward it is listed under.' },
      { id: 'settlement_extent', why: 'Checks that each point lies inside a GRID3 settlement extent.' },
    ],
    notes: ['Warnings that do not stop the run (for example rows without coordinates) are shown beside the result.'],
  },
  {
    view: 'mlos-duplicate-checker',
    module: 'MLoS',
    endpoint: 'POST /duplicate-deep-search',
    what:
      'Finds pairs of settlements within the same ward that are probably the same place spelled differently, using how similar the names are and how far apart the coordinates are. Each pair is listed so an analyst can decide whether it is a true duplicate.',
    before: [
      'Latitude / longitude columns, and a unique code for each record (built for the run when absent). Blank unique codes stop the run.',
      'If you turn on “Cross-reference source”, the file needs a column named Source (a differently-cased heading such as “source” is renamed for you).',
    ],
    steps: [
      'Choose the settlement list.',
      'Set the text similarity threshold (1–100). A higher number only pairs names that are nearly identical; a lower one is looser and finds more pairs.',
      'Optionally turn on “Cross-reference source” to use each record’s Source to help decide whether two settlements are the same.',
      'Run, then go through the pairs table and record a decision for each pair.',
    ],
    inputs: [
      { name: 'Settlement list (MLoS file)', required: true, detail: `${SETTLEMENT_FILE_TYPES}.` },
      { name: 'Text Similarity Threshold', required: true, detail: 'Whole number from 1 to 100.' },
      { name: 'Cross-reference source', required: false, detail: 'Needs the Source column described above.' },
    ],
    outputs: ['A CSV named “Potential Duplicate Settlements” with one row per candidate pair.', 'On the page: coverage cards, a breakdown chart, and the pairs table for review.'],
    tables: [],
    notes: ['The fuzzy comparison of every pair in a ward can run for minutes on a large list; the page stays usable while it runs.'],
  },
  {
    view: 'mlos-coordinate-review',
    module: 'MLoS',
    endpoint: 'POST /coordinate_review',
    what:
      'Judges whether each settlement’s original coordinate should be kept. It finds the same settlement in other sources by name similarity, measures how far each source’s point is from the original, and checks whether the points fall inside the GRID3 extent and near GPS tracks. The guide for the analyst is agreement between sources, not a pass/fail score for any one of them.',
    before: [
      'A sources workbook with one well-named sheet per source (or a zip of well-named files). Each sheet needs coordinate columns; a sheet without them stops the run and names the sheet.',
      'A compiled GPS tracks file covering the same area.',
    ],
    steps: [
      'Choose the settlement list (the baseline), the sources workbook (or zip) and the tracks file.',
      'Tick “Use OSM” to include OpenStreetMap places as one more source.',
      'Run and wait; this is one of the heavier tools.',
      'Review each settlement’s agreement result and download the reviewed CSV.',
    ],
    inputs: [
      { name: 'Settlement list', required: true, detail: '.csv, .xlsx, .xls — the baseline settlements.' },
      { name: 'Sources', required: true, detail: '.xlsx / .xls with one sheet per source, or a .zip of files.' },
      { name: 'Tracks file', required: true, detail: 'A compiled GTS tracks file: .gpkg, .kml, .shp, .sqlite, .csv, .xlsx or .xls.' },
      { name: 'Use OSM', required: false, detail: 'Adds OpenStreetMap places to the review.' },
    ],
    outputs: ['A reviewed CSV (…_reviewed_<date>.csv) with the distances, agreement and recommendation for each settlement.', 'On the page: summary cards, a breakdown chart, and the results table with each source’s point.'],
    tables: [
      { id: 'wards', why: 'Gives each point its ward so sources can be compared within the right area.' },
      { id: 'settlement_extent', why: 'Tests whether each source’s point is inside the GRID3 extent.' },
      { id: 'osm', why: 'Only when “Use OSM” is on: the OpenStreetMap places read for the area under review.' },
    ],
    notes: [],
  },
  {
    view: 'mlos-ops',
    module: 'MLoS',
    endpoint: 'POST /qc/standardize · PATCH /qc/fixer · PATCH /mlos/validation',
    what:
      'Three clean-up operations on a master list, chosen with the switch at the top of the page. Standardize rewrites names consistently, Fixer corrects specific problems, and Update merges validated LGA data into the master list. Each shows a before/after comparison of what changed.',
    before: ['Upload a .csv if you want the before/after comparison; other file types still run but are not compared.'],
    steps: [
      'Pick the operation: Standardize, Fixer or Update.',
      'Standardize: choose the file and run. It removes extra whitespace, capitalizes entries and expands abbreviations (for example Ang to Anguwar).',
      'Fixer: choose the file, then tick what to fix: shift points that are too close together (this also needs the state), fill in missing global IDs, and populate take-off points.',
      'Update: choose the MLoS file and one or more LGA validation files (one file or sheet per LGA), then choose the policy, MLoS or MP, so the right column names are used.',
      'Read the changes table and cards, and download the output CSV.',
    ],
    inputs: [
      { name: 'Settlement list / MLoS file', required: true, detail: `${SETTLEMENT_FILE_TYPES}.` },
      { name: 'Fixer options', required: false, detail: 'Shift proximity-violating points (needs State), populate missing global IDs, populate take-off points.' },
      { name: 'LGA validation files (Update)', required: true, detail: 'One or more .csv or .xlsx files; every sheet of a workbook is read.' },
      { name: 'Purpose (Update)', required: true, detail: 'MLOS or MP; decides which column names the validation data uses.' },
    ],
    outputs: ['A CSV: …_standardized_<date>.csv, …_fixed_<date>.csv or …_updated_<date>.csv (Update keeps exactly the columns of the MLoS you uploaded).', 'On the page: change cards and a table of every record that changed.'],
    tables: [
      { id: 'wards', why: 'Fixer (shifting points): ward boundaries to keep a moved point in its ward. Update: the correct ward and LGA names for the state.' },
      { id: 'settlement_extent', why: 'Fixer (shifting points): keeps a moved point inside the settlement extent.' },
    ],
    notes: [
      'Standardize needs no database tables. Fixer reads tables only when shifting points. Update reads the ward table for the state in the validation data, which must contain a single state.',
    ],
  },

  {
    view: 'mlos-admin-standardize',
    module: 'MLoS',
    endpoint: 'POST /qc/standardize/admin',
    what:
      'Standardizes the state, LGA and ward names of a master list to the ward boundary: names are title-cased, then each LGA and each ward (within its LGA) is matched to the spelling in the boundary layer. The ingest note on the page compares the number of unique states, LGAs and wards in the upload with the standardized file.',
    before: [
      'The file needs state, LGA, ward and settlement name columns, and the state names must be spelled in full (Akwa Ibom, not AKS) so they can be found in the ward boundary.',
    ],
    steps: [
      'Choose the MLoS file and run.',
      'Read the ingest note: the unique states, LGAs and wards in the upload and in the standardized file. An LGA is counted within its state and a ward within its LGA.',
      'If any of the three is lower in the output, a warning says so. Names that were matched to the same boundary name are merged into one, so check the standardized names before using the file. The warning never blocks the result.',
      'Download the standardized CSV.',
    ],
    inputs: [{ name: 'Settlement list / MLoS file', required: true, detail: `${SETTLEMENT_FILE_TYPES}.` }],
    outputs: [
      'A CSV: …_admin_standardized.csv with the same rows and columns as the upload.',
      'On the page: the ingest note (unique states, LGAs and wards, before and after) and any warnings.',
    ],
    tables: [{ id: 'wards', why: 'The correct spelling of each state, LGA and ward name that the file’s names are matched to.' }],
    notes: [
      'A lower count in the output is not always a mistake: two spellings of the same ward become one name. It is a warning so that a wrong match can be seen. States the boundary does not have are named in a warning, and their LGAs and wards are left as they were.',
    ],
  },

  // ------------------------------------------------------------------------------------------- Tracking
  {
    view: 'h2h',
    module: 'Tracking',
    endpoint: 'POST /tracking/gridded',
    what:
      'Measures house-to-house coverage for one campaign day: which planned settlements were visited, using the GPS tracks and the settlements’ gridded target areas. The result is the planned list updated with visitation, plus summaries by state and LGA.',
    before: [
      'A planned settlements file (the DIP) with a state column and the settlement codes the target-area tables use.',
      'GPS tracks covering the day. They are clipped to the states in the plan.',
      'The target areas of those states must already be loaded in the database (generate them with the Target Area Generator).',
    ],
    steps: [
      'Choose the planned settlements file and the GPS tracks.',
      'Enter the analysis day, and turn on “Mop-up day” if it is a mop-up.',
      'Tick “Generate daily reports” if you also want the chart reports for the day.',
      'Run, then read coverage and visitation on the cards, charts, map and settlement table, and download the results.',
    ],
    inputs: [
      { name: 'Planned settlements (DIP file)', required: true, detail: `${SETTLEMENT_FILE_TYPES}.` },
      { name: 'GPS tracks', required: true, detail: `${TRACK_FILE_TYPES}.` },
      { name: 'Analysis day', required: true, detail: 'The campaign day number to evaluate.' },
      { name: 'Mop-up day', required: false, detail: 'Marks the day as a mop-up.' },
      { name: 'Generate daily reports', required: false, detail: 'Also produces the daily report charts.' },
    ],
    outputs: ['The updated planned list with visitation for the day, downloadable, and the coverage summary tables.', 'On the page: coverage and visitation cards, state and LGA charts, a map and the settlement list.'],
    tables: [
      { id: 'states', why: 'Clips the tracks to the campaign’s states.' },
      { id: 'ta', why: 'The voronoi target area each track is counted against.' },
      { id: 'gridded_ta', why: 'The grid cells that are marked visited.' },
    ],
    notes: ['If no tracks fall inside the chosen states the run stops with “No Tracks within …”.'],
  },
  {
    view: 'reach',
    module: 'Tracking',
    endpoint: 'POST /validation',
    what:
      'Triangulates visitation across several data sources (for example form submissions and GPS tracks) to decide, settlement by settlement, whether it was reached. Settlements can be matched to submissions by coordinates, by name, or both.',
    before: [
      'A planned settlements file with state, LGA, ward and settlement columns.',
      'The data sources as a workbook (one sheet per source) or a zip of submission files.',
    ],
    steps: [
      'Choose the planned settlements and the data sources.',
      'Optionally add a GPS tracks file.',
      'Choose the triangulation method: by coordinates, by settlement name, or both.',
      'Run; read the reach and visitation cards, the source breakdown, the map and the settlement list, and download the CSV.',
    ],
    inputs: [
      { name: 'Planned settlements', required: true, detail: `${SETTLEMENT_FILE_TYPES}.` },
      { name: 'Data sources', required: true, detail: '.zip of submissions, or an .xlsx / .xls workbook with one sheet per source.' },
      { name: 'Tracks', required: false, detail: `${TRACK_FILE_TYPES}.` },
      { name: 'Triangulation method', required: true, detail: 'Coordinates, settlement name, or both (the default).' },
    ],
    outputs: ['A CSV of the planned settlements with the reach result and the evidence found in each source.', 'On the page: counts, accessibility and population cards, charts by source, state and LGA, a map and the settlement list.'],
    tables: [{ id: 'wards', why: 'Ward boundaries for matching settlements by name within the right ward.' }],
    notes: [],
  },
  {
    view: 'device-tracking',
    module: 'Tracking',
    endpoint: 'POST /tracking/devices',
    what:
      'Reviews which teams and devices sent GPS tracks each day: how many were deployed and reporting, which days each team missed, flags for devices and low work rates, and team codes that are invalid or shared between teams.',
    before: [
      'Team codes in the tracks must contain the campaign code, for example IBRA1 inside KE-BRK-GAD-IBRA1-003.',
      'For vaccine-buddy devices, an optional mapping of device ID to team code.',
    ],
    steps: [
      'Choose the GPS tracks file.',
      'Type the campaign code that appears inside every team code.',
      'Optionally add the vaccine-buddy mapping.',
      'Run; use the filters, the heat grid of days against teams, the missed-days list and the flag sets, and download the Excel workbooks.',
    ],
    inputs: [
      { name: 'GTS tracks', required: true, detail: `${TRACK_FILE_TYPES}.` },
      { name: 'Campaign code', required: true, detail: 'The text inside every team code, such as IBRA1.' },
      { name: 'Vaccine-buddy mapping', required: false, detail: '.csv, .xlsx or .xls with the device ID and the team code.' },
    ],
    outputs: ['Excel downloads of the line list and flagged sets.', 'On the page: KPIs, teams and devices charts, the day heat grid, missed days, and device-type sections.'],
    tables: [
      { id: 'team_code', why: 'Turns the admin code inside a team code into its state, LGA and ward.' },
      { id: 'wards', why: 'Where a code is not in team_code, the ward is found by the track’s location.' },
    ],
    notes: [],
  },
  {
    view: 'contact-analysis',
    module: 'Tracking',
    endpoint: 'POST /contact_analysis',
    what:
      'Compares a baseline settlement list with previous campaign rounds to show how often, and how recently, each settlement was contacted, and how much of each area is covered over time.',
    before: [
      'A baseline settlement list with state, LGA, ward and settlement names.',
      'A workbook of previous campaigns with one sheet per round.',
    ],
    steps: [
      'Choose the baseline list and the previous campaigns workbook.',
      'Run; read the contact, coverage and summary cards, the charts by group, the map and the settlement list.',
      'Download the updated baseline CSV.',
    ],
    inputs: [
      { name: 'Baseline settlement list', required: true, detail: `${SETTLEMENT_FILE_TYPES}.` },
      { name: 'Previous campaigns workbook', required: true, detail: '.xlsx or .xls, one sheet per campaign round.' },
    ],
    outputs: ['The baseline list as a CSV with contact columns added for each round.', 'On the page: contact and coverage cards, charts by group, a map and the settlement list.'],
    tables: [{ id: 'wards', why: 'Ward boundaries for the states in the baseline, to place settlements and measure coverage by ward.' }],
    notes: [],
  },

  // ------------------------------------------------------------------------------------------ Campaign
  {
    view: 'target-area',
    module: 'Campaign',
    endpoint: 'POST /ta/generate_ta',
    what:
      'Generates the voronoi and gridded target areas for each settlement in a master list. These are what the Tracking tools later count GPS tracks against.',
    before: [
      'The MLoS needs a State column spelled as a Nigerian state. A state that is blank or misspelled is skipped, with the reason, instead of stopping the run.',
      'If you supply a planned list, its identifiers must match the MLoS by the method you choose.',
    ],
    steps: [
      'Choose the MLoS.',
      'Optionally add a planned settlements list; the target area is then cut down to just those settlements.',
      'Choose how to match the planned list to the MLoS: by the concatenated admin names (concat) or by UUID.',
      'Run. It generates one state at a time, so a large run takes a while.',
      'Read which states ran and which were skipped, and download the zip.',
    ],
    inputs: [
      { name: 'Master list of settlements (MLoS)', required: true, detail: `${SETTLEMENT_FILE_TYPES}.` },
      { name: 'Planned settlements list', required: false, detail: 'Subsets the target area to this list.' },
      { name: 'Unique identifier method', required: false, detail: 'concat or uuid; used only with a planned list.' },
    ],
    outputs: ['target_area_datasets.zip with the voronoi and gridded target-area layers (and the subset layers when a planned list was given).', 'On the page: summary cards, a chart by state, the states that ran or were skipped, and a geography breakdown.'],
    tables: [
      { id: 'wards', why: 'Ward boundaries of each state.' },
      { id: 'settlement_extent', why: 'The GRID3 extent the voronoi is limited to.' },
      { id: 'grids', why: 'The base grid cut into gridded target areas.' },
      { id: 'obuildings_fp', why: 'Building footprints of each state.' },
    ],
    notes: ['All four tables must hold data for each state in the MLoS; a state without data is skipped with a reason.'],
  },
  {
    view: 'target-area-buffer',
    module: 'Campaign',
    endpoint: 'POST /ta/generate_ta/buffer',
    what:
      'Generates a voronoi and gridded target area straight from a planned settlement list by drawing a buffer around each point. It is meant for RES/RIC and nomadic vaccination activities, where there is no master list to build on.',
    before: ['The planned list needs latitude and longitude. Rows without a usable coordinate are left out.'],
    steps: [
      'Choose the planned settlement list.',
      'Set the buffer distance in metres, from 100 to 400 (200 by default).',
      'Run and download the zip.',
    ],
    inputs: [
      { name: 'Planned settlement list', required: true, detail: `${SETTLEMENT_FILE_TYPES}.` },
      { name: 'Buffer distance', required: false, detail: 'Metres, between 100 and 400. Default 200.' },
    ],
    outputs: ['A zip of the buffer voronoi and gridded target-area layers.', 'On the page: summary cards for what was generated.'],
    tables: [],
    notes: ['Works entirely from the file you upload; the database is not used.'],
  },
  {
    view: 'campaign-checkout',
    module: 'Campaign',
    endpoint: 'POST /campaign/checkout',
    what:
      'Brings a versioned SpatiaLite checkout up to date with a new MLoS: changed settlements are updated, new ones added and ones no longer in the MLoS removed. You download the updated database along with the settlement table as CSV.',
    before: [
      'A checkout file (.sqlite, .db or .gpkg) that contains the two views master_list_settlement_update_view and mlos_takeoffpoint_view.',
      'If the new MLoS has take-off points that the checkout does not know, a table of the new take-off points with coordinates must be added; the page says when it is needed.',
    ],
    steps: [
      'Choose the new MLoS and the current checkout database.',
      'Add the new take-off points file if the page asks for it.',
      'Run and read the indicators: how many settlements were updated, added and removed.',
      'Download the updated checkout.',
    ],
    inputs: [
      { name: 'New MLoS (settlement list)', required: true, detail: `${SETTLEMENT_FILE_TYPES}.` },
      { name: 'Current checkout database', required: true, detail: '.sqlite, .db or .gpkg with the settlement and take-off point views.' },
      { name: 'New take-off points', required: false, detail: 'Required only when the MLoS introduces take-off points the checkout lacks.' },
    ],
    outputs: ['A zip with the updated checkout database and the updated settlement table as CSV.', 'On the page: indicator cards and a result summary.'],
    tables: [
      { id: 'wards', why: 'Gives the state, LGA and ward codes for the settlements.' },
      { id: 'checkout_views', why: 'Read from the checkout file you upload, not from PostgreSQL.' },
    ],
    notes: ['Changes are made to the checkout’s settlements view only; the original file you uploaded is not modified.'],
  },

  // ------------------------------------------------------------------------------------------- Compiler
  {
    view: 'compiler-tracks',
    module: 'Compiler',
    endpoint: 'POST /compiler/tracks',
    what:
      'Combines many individual GPS track files into one dataset, optionally clipped to chosen states, and serves it as a single GeoPackage. Run it before any Tracking tool.',
    before: ['Track files with a team code and coordinates or line geometry. A zip of track files is the usual way to upload many at once.'],
    steps: [
      'Choose the tracks file: a single file or a .zip of many.',
      'Optionally pick the states to clip to.',
      'Set the track file extension if the zip holds a mix, and choose whether to remove invalid tracks.',
      'Run. When it finishes, the GeoPackage is offered as a Download link. It is a file for the other tools, so the page does not map it.',
    ],
    inputs: [
      { name: 'Tracks file', required: true, detail: '.zip, .csv, .xlsx, .xls, .sqlite, .gpkg, .kml or .kmz.' },
      { name: 'Clip to states', required: false, detail: 'One or more states; tracks outside them are dropped.' },
      { name: 'Track file extension', required: false, detail: 'Which files inside a zip to read.' },
      { name: 'Remove invalid tracks', required: false, detail: 'Drops tracks that fail the validity checks.' },
    ],
    outputs: ['compiled_tracks_<timestamp>.gpkg, a GeoPackage of the combined tracks.', 'A warning about memory when the upload is large for the browser.'],
    tables: [{ id: 'states', why: 'Only when you clip to states: the boundaries the tracks are clipped to.' }],
    notes: ['The result is served in large chunks, so it becomes available as soon as the backend has finished.'],
  },
  {
    view: 'compiler-disaggregate',
    module: 'Compiler',
    endpoint: 'POST /compiler/disaggregate',
    what:
      'Splits a master list into one Excel sheet per State, LGA or Ward, each formatted with borders and data-validation drop-downs, so field teams can fill in their own sheet.',
    before: ['The file needs the State, LGA and Ward columns for the level you split by.'],
    steps: ['Choose the MLoS file.', 'Choose the level: State, LGA or Ward.', 'Run and download the workbook.'],
    inputs: [
      { name: 'MLoS file', required: true, detail: '.csv, .xlsx or .xls.' },
      { name: 'Level', required: true, detail: 'State, LGA or Ward.' },
    ],
    outputs: ['An Excel workbook with one sheet per unit. If the uploaded workbook has data-validation rules (drop-downs, dependent drop-downs, number limits), every sheet gets exactly those rules, with the lists and named ranges they use copied in as hidden sheets. Otherwise the preset columns (accessibility, habitational status, day of activity and so on) get the standard drop-down lists.', 'On the page: title cards, a chart of settlements per unit and a preview.'],
    tables: [],
    notes: ['Works entirely from the file you upload; the database is not used.'],
  },
  {
    view: 'compiler-lga-data',
    module: 'Compiler',
    endpoint: 'POST /compiler/lga_data',
    what:
      'Merges per-LGA validation datasets into one combined dataset, with state, LGA and ward names corrected to the official spelling, ready for Update in MLoS tools.',
    before: ['All files must be for one state. If more than one state is found, the run stops and names them.'],
    steps: [
      'Upload a zip of the LGA files (or a single workbook or CSV).',
      'If it is a zip, say the file extension inside it. The state field is accepted but not used.',
      'Run. The page checks the files first and shows what it found, then download the combined CSV.',
    ],
    inputs: [
      { name: 'LGA data file', required: true, detail: '.zip, .xlsx, .xls or .csv.' },
      { name: 'File extension inside the zip', required: false, detail: 'Only matters when the upload is a zip.' },
    ],
    outputs: ['One combined CSV with duplicate unique codes removed and administrative names matched to the ward table.'],
    tables: [{ id: 'wards', why: 'The official ward and LGA names of the state, used to correct spelling.' }],
    notes: [],
  },

  // ------------------------------------------------------------------------------------------ Microplan
  {
    view: 'microplan-combine',
    module: 'Microplan',
    endpoint: 'POST /aggregator/dmp/combine',
    what:
      'Merges digitized microplan ward files into one settlement list and one special-places list, with a summary of what was assembled and from where.',
    before: ['A ZIP of ZIPs: one zip per LGA, each containing that LGA’s ward-level CSV files.'],
    steps: [
      'Choose the zipped DMP folder.',
      'Choose “Expand (days to columns)” to turn the days into columns, or leave it to keep them as they are.',
      'Run and read the coverage summary and the records tables, then download the workbook.',
    ],
    inputs: [
      { name: 'DMP files', required: true, detail: '.zip of per-LGA .zip files.' },
      { name: 'Expand (days to columns)', required: false, detail: 'Expand turns the day entries into one column per day; keep leaves them.' },
    ],
    outputs: ['An Excel workbook with the combined settlements and special places.', 'On the page: title cards, composition breakdown, team coverage drill-down and the records.'],
    tables: [],
    notes: ['Works entirely from the file you upload; the database is not used.'],
  },
  {
    view: 'microplan-daily-plan',
    module: 'Microplan',
    endpoint: 'POST /microplan',
    what:
      'Adds a Day 1, Day 2, … column to a digitized micro plan, with “Yes” where the activity runs that day, so the plan can be read day by day.',
    before: ['The plan needs one column naming the activity days, for example “Day 1, Day 3”.'],
    steps: [
      'Choose the micro plan.',
      'Type the name of the activity day column; the page checks it against the file’s columns.',
      'Run, preview the result and download the CSV.',
    ],
    inputs: [
      { name: 'Micro plan (DIP)', required: true, detail: '.csv, .xlsx or .xls.' },
      { name: 'Activity day column (day_col)', required: true, detail: 'The heading of the column holding the days.' },
    ],
    outputs: ['A CSV with the new Day columns, marked Yes where the activity runs.', 'On the page: summary cards, charts, a day heat grid and a preview table.'],
    tables: [],
    notes: ['Works entirely from the file you upload; the database is not used.'],
  },
  {
    view: 'microplan-standardize',
    module: 'Microplan',
    endpoint: 'POST /microplan/standardize',
    what:
      'Rewrites the activity day column as “Day 1, 3” (every digit written is a day) and the team codes as three-digit codes, with one row per team, and adds a QC Review sheet listing every entry it could not read cleanly.',
    before: ['A digitized micro plan with an activity day column and a team code column.'],
    steps: [
      'Choose the micro plan.',
      'Name the activity day column and the team code column (the page suggests them when it can).',
      'Leave “split teams” ticked to put each team on its own row, or untick it to keep the cell as written.',
      'Run, read the overview and review tables, and download the workbook.',
    ],
    inputs: [
      { name: 'Micro plan (DIP)', required: true, detail: '.csv, .xlsx or .xls.' },
      { name: 'Activity day column', required: false, detail: 'Becomes “Day 1, 3”.' },
      { name: 'Team code column', required: false, detail: 'Becomes three-digit codes (012). H2H is dropped; SP and FP are kept (SP003).' },
      { name: 'Split teams into rows', required: false, detail: 'On by default.' },
    ],
    outputs: ['An Excel workbook with the standardized plan and a QC Review sheet.', 'On the page: an overview, the records, and a review table of flagged entries.'],
    tables: [],
    notes: [
      'Team code prefixes: H2H (house to house, the norm) is dropped and the number kept, so H2H12 becomes 012. SP (Special Team) and FP (Fixed Post) are kept when a number follows, and the number is padded to three digits, so SP03 becomes SP003 and FP7 becomes FP007. Other letters around a number (such as HH008) are dropped.',
      'SP and FP codes are valid team codes: they are not sent to the QC Review sheet, unless the number is above 999.',
      'Letters after a number are discarded like a prefix (99B becomes 099). A number written with a zero decimal (12.0, 5.0) becomes a whole number (012, 005).',
      'A 0 in the activity day or team code column counts as empty: it never becomes Day 0 or team 000. A row with nothing in both is left out; a row with only one is listed in QC Review.',
      'Works entirely from the file you upload; the database is not used.',
    ],
  },
  {
    view: 'microplan-validate',
    module: 'Microplan',
    endpoint: 'POST /dip/validator',
    what:
      'Cross-checks a compiled Daily Implementation Plan against its ward’s allocated field-team distribution: team-code coverage, per-ward staffing shortfalls, and the completeness of each team’s days of activity.',
    before: [
      'A compiled DIP with LGA, ward and team code columns.',
      'The team allocation file (the lowest and highest team code of each ward) if you want the allocation checks.',
    ],
    steps: [
      'Choose the compiled DIP.',
      'Optionally add the team allocation file.',
      'Run and read the title cards, the missing days and LGA breakdown, and the validated records table.',
    ],
    inputs: [
      { name: 'Compiled DIP', required: true, detail: '.csv, .xlsx or .xls.' },
      { name: 'Team allocation', required: false, detail: '.xlsx or .csv. Without it, only the checks that do not need the allocation run.' },
    ],
    outputs: ['The DIP with a validation column for each check, and the breakdowns on the page.'],
    tables: [],
    notes: ['Works entirely from the files you upload; the database is not used.'],
  },
  {
    view: 'microplan-merger',
    module: 'Microplan',
    endpoint: 'POST /dip/merger',
    what:
      'Interleaves each field team’s Daily Implementation Plan page with its Team Guide catchment-map page into one page-book PDF per LGA, zipped together as the LGA Map Book.',
    before: ['A zip of Team Guide map PDFs and a zip of the DIP PDFs, named so that each team’s pages match.'],
    steps: [
      'Choose the Team Guide Maps zip and the DIP zip.',
      'Choose the state, and optionally type the LGAs to build (leave it empty for every LGA in the state).',
      'Run, check the preflight notes, then download the map books.',
    ],
    inputs: [
      { name: 'Team Guide Maps', required: true, detail: '.zip of PDFs.' },
      { name: 'DIP files', required: true, detail: '.zip of PDFs.' },
      { name: 'State', required: false, detail: 'Needed when you name LGAs.' },
      { name: 'LGAs', required: false, detail: 'Names separated by commas; blank builds all.' },
    ],
    outputs: ['A zip of one merged PDF per LGA (the LGA Map Book).', 'On the page: title cards, an LGA chart, a table and a preview of the first book.'],
    tables: [{ id: 'lgas', why: 'Only when you type LGA names: matches them against the state’s LGA list.' }],
    notes: [],
  },
  {
    view: 'microplan-generator',
    module: 'Microplan',
    endpoint: 'POST /dip/generator',
    what:
      'Turns a compiled Daily Implementation Plan into one print-ready PDF per field team. A file can hold several states: each state is generated on its own, in batches of LGAs, so a large run never goes as a single request, and the results are counted and charted from state level down.',
    before: [
      'A compiled DIP with LGA, ward, team code and day of activity columns, and a State column when it holds more than one state.',
      'Turning on the team-allocation check needs the team allocation file. The page notes a known problem with that check; read the caveat on the page before using it.',
    ],
    steps: [
      'Choose the DIP file and name the team code and day-of-activity columns.',
      'Untick any state you do not want generated (an unticked state is skipped entirely), and choose how many LGAs go in each batch.',
      'Run and follow the progress card, which shows each state on its own row.',
      'Explore the results with the States, LGAs, Wards and Teams cards and the state, LGA and ward chart, filter the table, then download the PDFs.',
    ],
    inputs: [
      { name: 'DIP / Settlements file', required: true, detail: '.csv, .xlsx or .xls.' },
      { name: 'State', required: false, detail: 'The states in the file are listed to tick; without a State column the file is one run.' },
      { name: 'Team code and day-of-activity columns', required: true, detail: 'The headings in the file.' },
      { name: 'Download zip layout', required: false, detail: 'A folder per state (the default) or every PDF together.' },
      { name: 'Team allocation file', required: false, detail: 'Only with the allocation check.' },
      { name: 'Validate against team allocation', required: false, detail: 'See the caveat on the page.' },
    ],
    outputs: [
      'One PDF per team named “DIP of Team 012 Ward ward, LGA LGA State State.pdf” (team code, ward, LGA and state), zipped, with a folder per state unless you choose the flat layout.',
      'On the page: States, LGAs, Wards and Teams cards (Teams split into H2H, SP and FP), a chart that starts at state level and drills into LGAs and wards, a preview and a filterable table. A state can be downloaded on its own.',
    ],
    tables: [],
    notes: [
      'Works entirely from the files you upload; the database is not used.',
      'SP and FP in a team code mark Special Teams and Fixed Posts; every other team is H2H.',
      'The state, LGA, ward, team type and search filters sit in the table and drive the cards, the chart and the preview too.',
    ],
  },

  // ------------------------------------------------------------------------------------------ Reporting
  {
    view: 'daily-report',
    module: 'Reporting',
    endpoint: 'POST /reports/daily',
    what:
      'A bar-chart summary and an LGA breakdown of visitation status for a single campaign day, and/or its cumulative status to date.',
    before: [
      'A settlement list with a column for the campaign day and a column for coverage.',
      'The page lists known problems with this route; read the caveat on the page first.',
    ],
    steps: [
      'Choose the settlement list.',
      'Name the day column and the coverage column.',
      'Run and read the charts and the table.',
    ],
    inputs: [
      { name: 'Settlement list', required: true, detail: '.csv, .xlsx or .xls.' },
      { name: 'Day column (campaign_day_col)', required: true, detail: 'For example Day 4.' },
      { name: 'Coverage column (coverage_col)', required: true, detail: 'For example Settlement Coverage.' },
    ],
    outputs: ['On the page: summary cards, count-by-state chart, and a gallery of the generated charts.'],
    tables: [],
    notes: ['Works entirely from the file you upload; the database is not used.'],
  },
  {
    view: 'post-implementation',
    module: 'Reporting',
    endpoint: 'POST /reports/post',
    what:
      'Per-LGA summary pie charts and ward-level breakdown bar charts across a campaign settlement list, drawn live from the figures the backend returns.',
    before: ['A settlement list with state, LGA and ward columns and a status column.'],
    steps: ['Choose the settlement list.', 'Name the status column.', 'Run and browse the charts.'],
    inputs: [
      { name: 'Settlement list', required: true, detail: 'CSV or Excel, with State/LGA/Ward and a status column.' },
      { name: 'Status column (report_col)', required: true, detail: 'For example Settlement Coverage.' },
    ],
    outputs: ['On the page: summary cards, a count-by-state chart, and the chart gallery and table.'],
    tables: [],
    notes: ['Works entirely from the file you upload; the database is not used.'],
  },

  // ----------------------------------------------------------------------------------------- Data Access
  {
    view: 'uuid-checker',
    module: 'Data Access',
    endpoint: 'GET /uuid_check · POST /uuid_batch_checker',
    what:
      'Checks whether settlement UUIDs (eha_guid) are taken. A UUID is not available when it is already in the MLoS, or when it has been reserved by an earlier check or generation.',
    before: ['UUIDs must be valid version-4 UUIDs.'],
    steps: [
      'To check one UUID, paste it in the Single check box and press Check.',
      'To check many, use the batch check: upload a .csv or .txt of UUIDs, or open “paste” and enter one UUID per line, then run. The result table shows each UUID with its status and the reason.',
      'Available UUIDs are reserved when they are checked, so they will not be given to anyone else. Anything not wanted stays reserved until an admin clears the reservations.',
    ],
    inputs: [
      { name: 'UUID(s)', required: true, detail: 'One UUID, or a .csv / .txt file of them, or a pasted list with one UUID per line.' },
    ],
    outputs: ['For each UUID: Available, or Not available with the reason (in the MLoS, or reserved).'],
    tables: [{ id: 'mlos', why: 'A UUID found in its eha_guid column is “in the MLoS”.' }],
    notes: ['The reservations are a small local store (data/uuid_cache.db); Admin → UUID Cache shows how many there are.'],
  },
  {
    view: 'uuid-generator',
    module: 'Data Access',
    endpoint: 'GET /uuid_generate',
    what:
      'Generates new settlement UUIDs that are not in the MLoS and not reserved, and reserves them for you so they are never handed out twice.',
    before: ['Nothing beyond the database connection.'],
    steps: ['Enter how many you need (1 to 10,000).', 'Press Generate.', 'Copy the list or download it.'],
    inputs: [{ name: 'Number of UUIDs', required: true, detail: 'A whole number from 1 to 10,000.' }],
    outputs: ['The list of new UUIDs, and how many candidates had to be replaced because they were taken.'],
    tables: [{ id: 'mlos', why: 'Each candidate is checked against eha_guid before it is given out.' }],
    notes: ['If the requested number cannot be reached after several rounds, the tool reports how many it got and asks you to try again.'],
  },
]

export function findToolDoc(view: AppView): ToolDoc | undefined {
  return TOOL_DOCS.find((doc) => doc.view === view)
}

export function findModuleDoc(label: string): ModuleDoc | undefined {
  return MODULE_DOCS.find((doc) => doc.label === label)
}

export function findTable(id: string): DocTable | undefined {
  return DB_TABLES.find((table) => table.id === id)
}
