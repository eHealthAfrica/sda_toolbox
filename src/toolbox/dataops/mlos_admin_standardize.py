"""Data checks for the MLoS admin-name standardizer (POST /qc/standardize/admin).

The standardizer title-cases the state, LGA and ward names of a master list and matches each LGA and ward to the
spelling in the ward boundary layer (toolbox/mlos/validation/update/standardize.py::standardize_admin_records_to_boundary).
What can go wrong with it:

  * a file with no rows, or with two columns of the same header, has nothing to standardize or no single column to
    work on;
  * a file with no state, LGA, ward or settlement column cannot be standardized: the function reads all four;
  * a state, LGA or ward column that holds numbers (or nothing at all) stops the run with an opaque string error;
  * blank state, LGA or ward names are matched as the text 'nan', so those rows are left as they were: a warning
    counts them;
  * the states of the file are looked up in the boundary layer. A state it does not have is left unmatched: a warning
    names it;
  * the result must have the rows it was given, and it should have as many UNIQUE states, LGAs and wards as the
    upload had. Fewer means names were merged into one (a spelling variant matched to a boundary name, which is what
    the tool is for, but also what a wrong match looks like). That is only a warning: the file is still returned
    and can be downloaded. The numbers travel to the page in the X-Admin-Summary header, for its ingest note.

Only an empty file, a repeated header, missing admin columns or non-text admin columns stop a run. The column finder
is the tool's own (toolbox.mlos.get_admin_col, a fuzzy match) and is imported lazily so this module can be tested
without the fuzzy matching libraries; tests pass the found columns in directly.
"""
from __future__ import annotations

import json
from typing import Mapping, Optional

import pandas as pd

from toolbox.dataops.checks import Finding, Report, require_non_empty, require_text_columns, row_count_ratio

TOOL = 'mlos_admin_standardize'
SUMMARY_HEADER = 'X-Admin-Summary'
NAMES_SHOWN = 6
LEVELS = ('states', 'lgas', 'wards')
LEVEL_LABELS = {'states': 'states', 'lgas': 'LGAs', 'wards': 'wards'}
# The columns the standardizer reads; the settlement column is standardized with them.
COLUMN_LEVELS = ('state', 'lga', 'ward', 'settlement')
# The columns that make up a place's path; the page needs these three to list the names that changed.
ADMIN_PATH_LEVELS = ('state', 'lga', 'ward')
COLUMN_LABELS = {'state': 'state', 'lga': 'LGA', 'ward': 'ward', 'settlement': 'settlement'}

Columns = Mapping[str, Optional[str]]


def find_admin_columns(data: pd.DataFrame) -> dict[str, Optional[str]]:
    """The state, LGA, ward and settlement columns, matched the way the tool matches them; None for one it cannot find."""
    from toolbox.mlos import get_admin_col
    return {level: get_admin_col(data, level, error='ignore') for level in COLUMN_LEVELS}


def _names(data: pd.DataFrame, column: str) -> pd.Series:
    """The column with blank and whitespace-only cells as missing values, so they are never counted as a name."""
    values = data[column]
    blank = values.isna() | (values.astype(str).str.strip() == '')
    return values.mask(blank)


def count_admin_names(data: pd.DataFrame, columns: Columns) -> dict[str, int]:
    """Unique states, LGAs and wards. An LGA is counted per state and a ward per state and LGA, because the same LGA
    or ward name repeats across states and LGAs; a row with a blank part of the path is not counted at that level."""
    frame = pd.DataFrame({level: _names(data, columns[level]) for level in ('state', 'lga', 'ward')})
    return {
        'states': int(frame['state'].dropna().nunique()),
        'lgas': int(len(frame[['state', 'lga']].dropna().drop_duplicates())),
        'wards': int(len(frame[['state', 'lga', 'ward']].dropna().drop_duplicates())),
    }


def blank_admin_rows(data: pd.DataFrame, columns: Columns) -> int:
    """Rows with no state, LGA or ward name."""
    frame = pd.DataFrame({level: _names(data, columns[level]) for level in ('state', 'lga', 'ward')})
    return int(frame.isna().any(axis=1).sum())


def validate_input(data: pd.DataFrame, columns: Columns) -> Report:
    """Check the file the standardizer is about to run on. Raises DataContractError for what would stop it; returns a
    Report holding the warnings otherwise. `columns` is what `find_admin_columns` found."""
    report = Report(TOOL)

    empty = require_non_empty(data, 'The MLoS file', code='empty_mlos',
                              message='The MLoS file has no rows, so there is nothing to standardize.')
    report.add(empty)
    if empty is not None:
        return report.raise_if_fatal()

    names = [str(c) for c in data.columns]
    repeated = sorted({n for n in names if names.count(n) > 1})
    if repeated:
        report.add(Finding(
            'repeated_headers',
            f"{', '.join(repr(n) for n in repeated[:NAMES_SHOWN])} appear{'s' if len(repeated) == 1 else ''} as the "
            'header of more than one column, so the standardizer cannot tell them apart. '
            'Rename or remove the repeated columns.', True, {'columns': repeated[:20]}))
        return report.raise_if_fatal()

    missing = [COLUMN_LABELS[level] for level in COLUMN_LEVELS if not columns.get(level)]
    if missing:
        report.add(Finding(
            'missing_admin_columns',
            f"No {', '.join(missing)} column could be found in the file. The standardizer needs a state, LGA, ward "
            'and settlement name column: check the headers are spelled as in the MLoS template.',
            True, {'missing': missing, 'columns_found': names[:40]}))
        return report.raise_if_fatal()

    report.add(require_text_columns(
        data, [columns[level] for level in COLUMN_LEVELS], 'the MLoS file'))
    report.raise_if_fatal()

    blank = blank_admin_rows(data, columns)
    if blank:
        report.add(Finding(
            'blank_admin_names',
            f'{blank:,} row(s) have no state, LGA or ward name. They cannot be matched to the boundary and are '
            'left as they were.', False, {'rows': blank}))
    return report.raise_if_fatal()


def reduced_levels(before: Mapping[str, int], after: Mapping[str, int]) -> dict[str, tuple[int, int]]:
    """{level: (before, after)} for every level with fewer unique names in the output than in the upload."""
    return {level: (before[level], after[level]) for level in LEVELS if after[level] < before[level]}


def check_output(
    report: Report, before: Mapping[str, int], after: Mapping[str, int], rows_in: int, rows_out: int,
    states_not_found: Optional[list[str]] = None,
) -> Report:
    """Add warnings about the standardized table: rows gained or lost, fewer unique names, states with no boundary."""
    report.add(row_count_ratio(rows_out, rows_in, 'The standardized file', 'the upload', min_ratio=1.0, max_ratio=1.0))

    reduced = reduced_levels(before, after)
    if reduced:
        parts = [f'{LEVEL_LABELS[level]} {a:,} (was {b:,})' for level, (b, a) in reduced.items()]
        report.add(Finding(
            'admin_names_reduced',
            f"The standardized file has fewer unique names than the upload: {', '.join(parts)}. Names that were "
            'matched to the same boundary name are merged into one, so check the standardized names before using the file.',
            False, {level: {'before': b, 'after': a} for level, (b, a) in reduced.items()}))

    if states_not_found:
        shown = ', '.join(states_not_found[:NAMES_SHOWN])
        more = f' and {len(states_not_found) - NAMES_SHOWN} more' if len(states_not_found) > NAMES_SHOWN else ''
        report.add(Finding(
            'states_not_in_boundary',
            f'{shown}{more} could not be found in the ward boundary layer, so their LGA and ward names were not '
            'matched. Check the state names are spelled in full (for example Akwa Ibom, not AKS).',
            False, {'states': states_not_found[:20]}))
    report.log()
    return report


def summary(before: Mapping[str, int], after: Mapping[str, int], rows: int,
            states_not_found: Optional[list[str]] = None, columns: Optional[Columns] = None) -> dict:
    """The numbers the page's ingest note shows. `columns` (what find_admin_columns found) tells the page which
    columns hold the state, LGA and ward names, so it can list the names that changed without guessing them again."""
    body = {
        'rows': int(rows),
        'input': {level: int(before[level]) for level in LEVELS},
        'output': {level: int(after[level]) for level in LEVELS},
        'states_not_found': list(states_not_found or [])[:10],
    }
    if columns:
        body['columns'] = {level: str(columns[level]) for level in ADMIN_PATH_LEVELS if columns.get(level)}
    return body


def response_headers(report: Report, before: Mapping[str, int], after: Mapping[str, int], rows: int,
                     states_not_found: Optional[list[str]] = None, columns: Optional[Columns] = None) -> dict[str, str]:
    """The data-warning header (when there is a warning) and the summary header, for the response."""
    return {**report.headers(), SUMMARY_HEADER: json.dumps(summary(before, after, rows, states_not_found, columns))}
