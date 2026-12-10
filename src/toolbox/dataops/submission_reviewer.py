"""Data checks for the campaign submission reviewer (POST /submission_reviewer).

The reviewer takes a campaign submissions file (with coordinates), places each submission in a ward by its
location and keeps only those whose recorded LGA and ward match the ones the location gives. What the file, or
the state chosen, can contain that stops it, or spoils it, without a message that says what to fix:

  * the file must have state, LGA, ward and settlement name columns. Without one, the run stops with a bare
    "could not be detected";
  * the four name columns are title-cased, so a column that holds numbers (or nothing at all) stops the run;
  * the file must have latitude and longitude columns that read as numbers. Without them the run stops with
    "Could not find both x and y fields";
  * when a state is chosen, only submissions of that state are kept. A file with none of them gives an empty
    result and the answer "No Records Passed QC", which does not say the state was the problem;
  * a submission with no usable location (blank, or not a real latitude/longitude, or 0,0) cannot be placed in a
    ward, so it fails the review;
  * a result in which most submissions failed usually means the LGA and ward names are spelled differently from
    the ward boundaries (the match needs at least 95% similarity), not that the submissions are wrong.

What stops a run is only what would have crashed it anyway, now with a message that says what to fix. Every
other finding is a warning, so it can never block someone's run. BAD_LOCATION_SHARE and FAILED_SHARE are first
guesses for the tool owners to confirm.

The column lookups are the tool's own (get_admin_col, GeomColumns), imported lazily so this module can be tested
without the spatial libraries; tests pass `find_admin_cols` and `find_geom_cols` instead.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping, Optional

import pandas as pd

from toolbox.dataops import thresholds
from toolbox.dataops.checks import Finding, Report, require_non_empty

TOOL = 'submission_reviewer'

ADMIN_FIELDS = ('state', 'lga', 'ward', 'settlement')
_FIELD_NAMES = {'state': 'state', 'lga': 'LGA', 'ward': 'ward', 'settlement': 'settlement name'}
# Share of the submissions with no usable location above which it is worth saying.
BAD_LOCATION_SHARE = thresholds.get('submission_reviewer.bad_location_share')
# Share of the submissions that failed the review above which it is worth saying.
FAILED_SHARE = thresholds.get('submission_reviewer.failed_share')
NAMES_SHOWN = 6


def _default_admin_finder(data: pd.DataFrame) -> Mapping[str, Optional[str]]:
    from toolbox.mlos import get_admin_col
    found: dict[str, Optional[str]] = {}
    for field in ADMIN_FIELDS:
        try:
            found[field] = get_admin_col(data, field, 'ignore')
        except Exception:
            found[field] = None
    return found


def _default_geom_finder(data: pd.DataFrame) -> Any:
    from toolbox.spatial_mgr import GeomColumns
    return GeomColumns.get_geom_cols(data, False)


def _is_text(series: pd.Series) -> bool:
    return pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series)


def validate_input(
    data: pd.DataFrame,
    state: Optional[str] = None,
    *,
    find_admin_cols: Optional[Callable[[pd.DataFrame], Mapping[str, Optional[str]]]] = None,
    find_geom_cols: Optional[Callable[[pd.DataFrame], Any]] = None,
) -> Report:
    """Check the submissions file and the state chosen (a state name, or None for every state). Raises
    DataContractError for what would stop the review; returns a Report holding the warnings otherwise."""
    find_admin_cols = find_admin_cols or _default_admin_finder
    find_geom_cols = find_geom_cols or _default_geom_finder
    report = Report(TOOL)

    empty = require_non_empty(data, 'The submissions file', code='empty_submissions',
                              message='The submissions file has no rows, so there is nothing to review.')
    report.add(empty)
    if empty is not None:
        return report.raise_if_fatal()

    try:
        found = dict(find_admin_cols(data) or {})
    except Exception:
        found = {}
    columns = {field: found.get(field) for field in ADMIN_FIELDS}
    missing = [field for field in ADMIN_FIELDS if columns[field] not in data.columns]
    if missing:
        report.add(Finding(
            'missing_admin_columns',
            f"The submissions file has no usable {', '.join(_FIELD_NAMES[f] for f in missing)} "
            f"column{'s' if len(missing) > 1 else ''}. The review compares the recorded names with the location, so "
            'it needs state, LGA, ward and settlement name columns.',
            True, {'missing': missing, 'columns_found': [str(c) for c in list(data.columns)[:40]]}))
    else:
        not_text = [columns[f] for f in ADMIN_FIELDS if not _is_text(data[columns[f]])]
        if not_text:
            report.add(Finding(
                'wrong_column_type',
                f"{', '.join(repr(c) for c in not_text)} should hold names but holds numbers or nothing at all. "
                'State, LGA, ward and settlement names must be text.', True, {'columns': not_text}))

    try:
        geom = find_geom_cols(data)
    except ImportError:
        geom = None
    except Exception:
        geom = None
    latitude, longitude = getattr(geom, 'latitude', None), getattr(geom, 'longitude', None)
    if latitude not in data.columns or longitude not in data.columns:
        report.add(Finding(
            'no_coordinate_columns',
            'The submissions file has no usable latitude and longitude columns. They must be numeric (decimal '
            'degrees); a single text value in a coordinate column stops it being read as coordinates.',
            True, {'columns_found': [str(c) for c in list(data.columns)[:40]]}))
    report.raise_if_fatal()

    rows = data
    if state:
        in_state = data[columns['state']].astype(str).str.strip().str.lower() == str(state).strip().lower()
        if not in_state.any():
            seen = sorted({str(v).strip().title() for v in data[columns['state']].dropna().unique()})
            report.add(Finding(
                'state_not_in_file',
                f"None of the submissions is in {str(state)!r}. The state column '{columns['state']}' holds "
                f"{', '.join(seen[:NAMES_SHOWN]) or 'no state names'}{' and more' if len(seen) > NAMES_SHOWN else ''}. "
                'Choose a state that is in the file, or leave the state blank to review every state.',
                True, {'state': str(state), 'states_in_file': seen[:20]}))
            return report.raise_if_fatal()
        rows = data.loc[in_state]

    lat = pd.to_numeric(rows[latitude], errors='coerce')
    lon = pd.to_numeric(rows[longitude], errors='coerce')
    bad = lat.isna() | lon.isna() | ~lat.between(-90, 90) | ~lon.between(-180, 180) | (lat.eq(0) & lon.eq(0))
    share = float(bad.mean())
    if bad.all():
        report.add(Finding(
            'no_usable_locations',
            'None of the submissions has a usable location (a number inside the valid latitude and longitude range, '
            'and not 0,0), so none can be placed in a ward.', True, {'rows': len(rows)}))
    elif share > BAD_LOCATION_SHARE:
        report.add(Finding(
            'unusable_locations',
            f'{share * 100:.0f}% of the submissions ({int(bad.sum()):,} of {len(rows):,}) have a blank or impossible '
            'location (outside valid latitude/longitude, or 0,0), so they cannot be placed in a ward and fail the review.',
            False, {'rows': int(bad.sum()), 'total': len(rows), 'share': round(share, 4)}))
    return report.raise_if_fatal()


def check_output(report: Report, rows_reviewed: int, rows_passed: int) -> Report:
    """Add a warning when most submissions failed. `rows_reviewed` is the number reviewed (those in the chosen
    state), `rows_passed` the number kept."""
    if rows_reviewed > 0:
        failed = rows_reviewed - rows_passed
        share = failed / rows_reviewed
        if share > FAILED_SHARE:
            report.add(Finding(
                'most_failed_review',
                f'{failed:,} of {rows_reviewed:,} submissions ({share * 100:.0f}%) failed the review. If that is more than '
                'expected, check that the LGA and ward names are spelled as the ward boundaries spell them (they must '
                'be at least 95% alike).', False,
                {'failed': failed, 'reviewed': rows_reviewed, 'share': round(share, 4)}))
    report.log()
    return report


def count_in_state(data: pd.DataFrame, state: Optional[str], *,
                   find_admin_cols: Optional[Callable[[pd.DataFrame], Mapping[str, Optional[str]]]] = None) -> int:
    """How many submissions the review will look at: those in the chosen state, or all of them."""
    if not state:
        return len(data)
    find_admin_cols = find_admin_cols or _default_admin_finder
    column = (find_admin_cols(data) or {}).get('state')
    if column not in data.columns:
        return len(data)
    return int((data[column].astype(str).str.strip().str.lower() == str(state).strip().lower()).sum())
