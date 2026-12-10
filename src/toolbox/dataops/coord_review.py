"""Data checks for the MLoS coordinate review (POST /coordinate_review).

The review matches every MLoS settlement by name against the same ward in each other source (every sheet of
the sources workbook, and OSM when asked), then measures the distance between the matches and tests them
against the GRID3 extent and the GTS tracks. What it can get wrong, or fail on without saying why:

  * every source sheet, and the MLoS itself, must have state, LGA, ward and settlement name columns and numeric
    latitude/longitude columns. A sheet that has not (an empty one, a notes sheet, a different layout) stops
    the whole review with a bare "Missing ..." error;
  * a ward is only reviewed if its "State_LGA_Ward" name is found in the ward boundary layer. A ward spelled
    differently is skipped without a word, and so are all of its settlements;
  * a source in which nothing was matched usually means its names or admin names are spelled differently from
    the MLoS (the matching swallows its own errors, so nothing else says so);
  * a settlement with no usable location cannot have a distance, or a GRID3 / tracks test;
  * the result should hold one row per MLoS settlement; fewer usually means a unique code is used twice;
  * a sheet named "mlos" is replaced by the MLoS itself, and one named "osm" clashes with the OSM source.

What stops a run is only what would have crashed it anyway, now with a message that says what to fix. Every
other finding is a warning, so it can never block someone's run.

The column lookups are the tool's own (AdminColumns, GeomColumns), imported lazily so this module can be tested
without the spatial libraries; tests pass `find_admin_cols` and `find_geom_cols` instead.
"""
from __future__ import annotations

from typing import Any, Callable, Iterable, Mapping, Optional

import pandas as pd

from toolbox.dataops import thresholds
from toolbox.dataops.checks import Finding, Report, require_non_empty, row_count_ratio

TOOL = 'coordinate_review'

MLOS = 'mlos'
OSM = 'osm'
ADMIN_FIELDS = ('state', 'lga', 'ward', 'settlement')
NAMES_SHOWN = 6
MAX_ROW_RATIO = thresholds.get('row_count.max_ratio')
# The key under which the review records how many MLoS wards it could not find boundaries for
# (see coordinate_reviewer._review_settlement_coordinates).
WARD_COVERAGE_KEY = 'ward_coverage'


def _default_admin_finder(data: pd.DataFrame) -> Any:
    from toolbox.mlos import AdminColumns
    return AdminColumns.create_by_search(data)


def _default_geom_finder(data: pd.DataFrame) -> Any:
    from toolbox.spatial_mgr import GeomColumns
    return GeomColumns.get_geom_cols(data, True)


def validate_input(
    settlements: pd.DataFrame,
    sources: Mapping[str, pd.DataFrame],
    tracks: Any,
    use_osm: bool = False,
    *,
    find_admin_cols: Optional[Callable[[pd.DataFrame], Any]] = None,
    find_geom_cols: Optional[Callable[[pd.DataFrame], Any]] = None,
) -> Report:
    """Check the three inputs the review is about to run on. Raises DataContractError, naming every sheet
    that is a problem, for what would crash the review; returns a Report holding the warnings otherwise."""
    find_admin_cols = find_admin_cols or _default_admin_finder
    find_geom_cols = find_geom_cols or _default_geom_finder
    report = Report(TOOL)

    empty = require_non_empty(settlements, 'The MLoS file', code='empty_mlos',
                              message='The MLoS file has no rows, so there is nothing to review.')
    report.add(empty)
    if empty is not None:
        return report.raise_if_fatal()

    if not sources:
        report.add(Finding(
            'no_sources',
            'The sources workbook has no sheets to compare the MLoS against. Add one sheet per source, each with '
            'state, LGA, ward and settlement name columns and latitude/longitude columns.', True, {}))
        return report.raise_if_fatal()

    unusable: dict[str, int] = {}
    mlos_unusable = _frame_problems(report, settlements, 'The MLoS file', find_admin_cols, find_geom_cols)
    if mlos_unusable:
        unusable['the MLoS'] = mlos_unusable
    for name, frame in sources.items():
        n = _frame_problems(report, frame, f"Source '{name}'", find_admin_cols, find_geom_cols)
        if n:
            unusable[f"'{name}'"] = n
    report.add(_unusable_locations(unusable))
    report.add(_state_column(settlements, find_admin_cols))
    report.add(_reserved_names(sources, use_osm))
    report.add(_no_tracks(tracks))
    return report.raise_if_fatal()


def _frame_problems(
    report: Report, frame: pd.DataFrame, label: str,
    find_admin_cols: Callable[[pd.DataFrame], Any], find_geom_cols: Callable[[pd.DataFrame], Any],
) -> int:
    """Add a fatal finding to `report` for each thing `frame` is missing; return how many rows have no usable
    location (0 when the coordinate columns could not be found)."""
    if frame is None or len(frame.columns) == 0 or len(frame) == 0:
        report.add(Finding(
            'unusable_source', f'{label} is empty. Remove the sheet or fill it in.', True, {'label': label}))
        return 0

    try:
        admin = find_admin_cols(frame)
    except Exception:
        admin = None
    missing = [field for field in ADMIN_FIELDS if getattr(admin, field, None) not in frame.columns]
    if missing:
        report.add(Finding(
            'missing_admin_columns',
            f"{label} has no usable {', '.join(_FIELD_NAMES[f] for f in missing)} column"
            f"{'s' if len(missing) > 1 else ''}. Each source needs state, LGA, ward and settlement name columns.",
            True, {'label': label, 'missing': missing, 'columns_found': [str(c) for c in list(frame.columns)[:40]]}))

    try:
        found = find_geom_cols(frame)
    except ImportError:
        return 0
    except Exception:
        found = None
    latitude, longitude = getattr(found, 'latitude', None), getattr(found, 'longitude', None)
    if latitude not in frame.columns or longitude not in frame.columns:
        report.add(Finding(
            'no_coordinate_columns',
            f'{label} has no usable latitude and longitude columns. They must be numeric (decimal degrees); '
            'a single text value in a coordinate column stops it being read as coordinates.',
            True, {'label': label, 'columns_found': [str(c) for c in list(frame.columns)[:40]]}))
        return 0

    lat = pd.to_numeric(frame[latitude], errors='coerce')
    lon = pd.to_numeric(frame[longitude], errors='coerce')
    bad = lat.isna() | lon.isna() | ~lat.between(-90, 90) | ~lon.between(-180, 180) | (lat.eq(0) & lon.eq(0))
    return int(bad.sum())


_FIELD_NAMES = {'state': 'state', 'lga': 'LGA', 'ward': 'ward', 'settlement': 'settlement name'}


def _unusable_locations(unusable: dict[str, int]) -> Optional[Finding]:
    if not unusable:
        return None
    parts = ', '.join(f'{n:,} in {name}' for name, n in unusable.items())
    return Finding(
        'unusable_coordinates',
        f'Some settlements have a blank or impossible location (no number, outside valid latitude/longitude, or '
        f'0,0): {parts}. They cannot have a distance, GRID3 or tracks result.',
        False, {'unusable': unusable})


def _state_column(settlements: pd.DataFrame, find_admin_cols: Callable[[pd.DataFrame], Any]) -> Optional[Finding]:
    try:
        state = find_admin_cols(settlements).state
        column = settlements[state]
    except Exception:
        return None     # already reported as a missing column
    if not (pd.api.types.is_object_dtype(column) or pd.api.types.is_string_dtype(column)):
        return Finding(
            'state_not_text',
            f"The MLoS state column '{state}' does not hold state names (it is read as numbers or empty), so the "
            'review cannot look up the states.', True, {'column': state, 'dtype': str(column.dtype)})
    return None


def _reserved_names(sources: Mapping[str, Any], use_osm: bool) -> Optional[Finding]:
    clashes = [name for name in sources if str(name).strip().lower() == MLOS or (use_osm and str(name).strip().lower() == OSM)]
    if not clashes:
        return None
    return Finding(
        'reserved_source_name',
        f"The sources workbook has a sheet named {', '.join(repr(n) for n in clashes)}. That name is used by the "
        'review itself, so the sheet is replaced or ignored. Rename the sheet.',
        False, {'sheets': clashes})


def _no_tracks(tracks: Any) -> Optional[Finding]:
    try:
        empty = len(tracks) == 0
    except TypeError:
        return None
    if not empty:
        return None
    return Finding(
        'no_tracks',
        'The tracks file has no tracks, so no settlement can be shown as near the tracks.', False, {})


def _names(items: Iterable[Any]) -> str:
    names = [str(item) for item in items]
    shown = ', '.join(names[:NAMES_SHOWN])
    return shown + (f' and {len(names) - NAMES_SHOWN} more' if len(names) > NAMES_SHOWN else '')


def check_output(report: Report, result: pd.DataFrame, rows_in: int, sources: Iterable[str]) -> Report:
    """Add warnings about the finished review to `report`. `rows_in` is the number of MLoS settlements;
    `sources` are the names of the source sheets (and 'osm' when it was used), as they head the result's
    columns."""
    report.add(row_count_ratio(len(result), rows_in, 'The reviewed list', 'the MLoS', max_ratio=MAX_ROW_RATIO))

    if rows_in > 0:
        silent = [name for name in sources
                  if name not in result.columns or int(result[name].notna().sum()) == 0]
        if silent:
            message = (f'No MLoS settlement was matched in {_names(repr(n) for n in silent)}. Check that its settlement '
                       'and ward names are spelled the way the MLoS spells them.')
            if OSM in silent:
                message += ' For OSM, the OSM layer may also have failed to load (the review carries on without it).'
            report.add(Finding('source_no_matches', message, False, {'sources': silent}))

    coverage = getattr(result, 'attrs', {}).get(WARD_COVERAGE_KEY) or {}
    unmatched = coverage.get('unmatched') or []
    if unmatched:
        total = coverage.get('wards') or len(unmatched)
        report.add(Finding(
            'wards_not_found',
            f'{len(unmatched):,} of {total:,} wards in the MLoS were not found in the ward boundary layer by name '
            f'(State_LGA_Ward), so their settlements were not reviewed: {_names(unmatched)}. Check how those '
            'wards are spelled.',
            False, {'unmatched': list(unmatched)[:200], 'wards': total}))
    report.log()
    return report
