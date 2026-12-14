"""Data checks for Target Area generation (POST /ta/generate_ta and POST /ta/generate_ta/buffer).

What a Target Area run can get wrong without raising an error:

  * a settlement with a blank or impossible location (no number, outside valid degrees, or 0,0) is dropped
    before the areas are drawn, so it has no target area and nothing says so;
  * a settlement with no unique code (or GUID, with the UUID identifier) cannot be tracked or matched to the
    planned list, and a code used twice makes a state's settlements ambiguous (that state can be skipped);
  * planned settlements with no code, or whose codes are not found among the generated areas, give an empty
    or short planned subset;
  * a state that cannot run is left out of the result (the page lists it; this also puts it on the job);
  * the result can come back with fewer areas than settlements that were run, or with no grid cells.

What stops a run is only what would have crashed it anyway, now with a message that says what to fix: an
empty list, a list with no coordinate system, or no settlement with a usable location.

Every other finding is a warning, so it can never block someone's run. The one share threshold below is a
first guess: it should be confirmed, and can be moved or made fatal, by the people who generate Target Areas.

Kept free of geopandas (it only reads `.geometry.x/.y` and `.crs`) so it can be tested without the spatial
libraries.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional

import pandas as pd

from toolbox.dataops import thresholds
from toolbox.dataops.checks import (
    Finding, Report, max_duplicate_share, max_invalid_geometries, max_null_share, require_crs, require_non_empty,
    row_count_ratio,
)

TOOL = 'target_area'
BUFFER_TOOL = 'target_area_buffer'

# The result should hold about one area per settlement that was run. Some are legitimately merged (the same
# point listed twice), so this only speaks up when more than this share is missing.
MIN_RESULT_SHARE = thresholds.get('target_area.min_result_share')
STATES_SHOWN = 6


def _unusable_locations(frame: Any) -> Optional[tuple[pd.Series, pd.Series, pd.Series, pd.Series]]:
    """(unusable, blank, impossible, origin) masks for the points in `frame.geometry`, or None when the
    geometry is not made of points (nothing to judge)."""
    try:
        geometry = frame.geometry
        lon = pd.to_numeric(geometry.x, errors='coerce')
        lat = pd.to_numeric(geometry.y, errors='coerce')
    except Exception:
        return None
    blank = lon.isna() | lat.isna()
    geographic = getattr(getattr(frame, 'crs', None), 'is_geographic', True)
    impossible = (~blank & (~lat.between(-90, 90) | ~lon.between(-180, 180))) if geographic else blank & False
    origin = ~blank & lon.eq(0) & lat.eq(0)
    return blank | impossible | origin, blank, impossible, origin


def _coordinates(frame: Any, label: str, *, what_happens: str) -> Optional[Finding]:
    found = _unusable_locations(frame)
    if found is None or len(frame) == 0:
        return None
    unusable, blank, impossible, origin = found
    n, total = int(unusable.sum()), len(frame)
    if n == 0:
        return None
    details = {'unusable': n, 'blank': int(blank.sum()), 'impossible': int(impossible.sum()),
               'origin': int(origin.sum()), 'total': total}
    if n == total:
        return Finding(
            'no_usable_coordinates',
            f'None of the {total:,} settlements in {label} has a usable location (no number, outside valid '
            'latitude/longitude, or 0,0), so no Target Area can be drawn. Check the latitude and longitude columns.',
            True, details)
    return Finding(
        'unusable_coordinates',
        f'{n:,} of {total:,} settlements in {label} ({n / total * 100:.1f}%) have a blank or impossible location '
        f'(no number, outside valid latitude/longitude, or 0,0), so {what_happens}.',
        False, details)


def validate_input(
    settlements: Any,
    unique_col: str,
    *,
    unique_code_built: bool = False,
) -> Report:
    """Check the master list the Target Area is about to be generated from (before settlements with no
    location are dropped; `unique_col` is the column the areas are tracked and matched on, and
    `unique_code_built` says it was made from the admin names because the file had no code). Raises
    DataContractError for what would crash the run; returns a Report holding the warnings otherwise."""
    report = Report(TOOL)

    empty = require_non_empty(settlements, 'The master list', code='empty_master_list',
                              message='The master list has no rows, so there is nothing to generate.')
    report.add(empty)
    if empty is not None:
        return report.raise_if_fatal()

    report.add(
        require_crs(settlements, 'The master list'),
        _coordinates(settlements, 'the master list', what_happens='they are left out of the Target Area'),
        _blank_codes(settlements, unique_col, unique_code_built),
        max_duplicate_share(
            settlements, unique_col, 'the master list', warn_above=0.0, code='duplicate_unique_codes',
            message="{n:,} settlement(s) repeat a code already used in '{column}'. Settlements that share a code "
                    "cannot be told apart, and a state with duplicates may be skipped."),
    )
    return report.raise_if_fatal()


def _blank_codes(settlements: Any, unique_col: str, built: bool) -> Optional[Finding]:
    if built:
        message = ("{n:,} settlement(s) are missing a state, LGA, ward or settlement name, so no unique code could "
                   "be built for them and they cannot be tracked or matched to the planned list.")
    else:
        message = ("{n:,} settlement(s) have no value in '{column}', so they cannot be tracked or matched to the "
                   "planned list.")
    return max_null_share(
        settlements, unique_col, 'the master list', warn_above=0.0, code='missing_unique_codes', message=message)


def check_planned(report: Report, planned: Any, unique_col: str) -> Report:
    """Add warnings about the planned settlement list (after it has been given its `unique_col`)."""
    if planned is None:
        return report
    if len(planned) == 0:
        report.add(Finding('empty_planned_list', 'The planned settlement list has no rows, so the planned '
                           'subset will be empty.', False, {'rows': 0}))
        return report
    report.add(max_null_share(
        planned, unique_col, 'the planned list', warn_above=0.0, code='planned_missing_codes',
        message="{n:,} planned settlement(s) have no value in '{column}', so they cannot be matched to the "
                "generated target areas."))
    return report


def _names(items: Iterable[Any]) -> str:
    names = [str(getattr(item, 'state', item)) for item in items]
    shown = ', '.join(names[:STATES_SHOWN])
    return shown + (f' and {len(names) - STATES_SHOWN} more' if len(names) > STATES_SHOWN else '')


def check_output(
    report: Report,
    voronoi: Any,
    gridded: Any,
    *,
    rows_expected: int,
    skipped_states: Iterable[Any] = (),
    planned_requested: Optional[int] = None,
    planned_matched: Optional[int] = None,
) -> Report:
    """Add warnings about the finished Target Area to `report`. `rows_expected` is how many settlements
    were run (those in the states that ran). `skipped_states` are the run summary's skipped states."""
    skipped = list(skipped_states)
    if skipped:
        report.add(Finding(
            'states_skipped',
            f'{len(skipped):,} state(s) were left out of the result: {_names(skipped)}. The reason for each is '
            'in the run summary on the Target Area page.',
            False, {'skipped': [str(getattr(item, 'state', item)) for item in skipped]}))

    if planned_requested and planned_matched is not None and planned_matched < planned_requested:
        missing = planned_requested - planned_matched
        report.add(Finding(
            'planned_not_found',
            f'Only {planned_matched:,} of {planned_requested:,} planned settlements were found in the generated '
            f'target areas; {missing:,} were not. Check that the planned list uses the same codes as the master '
            'list and that its states were generated.',
            False, {'requested': planned_requested, 'matched': planned_matched}))

    report.add(
        row_count_ratio(len(voronoi), rows_expected, 'The Target Area result', 'the settlements that were run',
                        min_ratio=MIN_RESULT_SHARE, code='settlements_missing'),
        _no_grid_cells(voronoi, gridded),
        max_invalid_geometries(voronoi, 'the voronoi areas', warn_above=0.0, fail_above=None),
    )
    report.log()
    return report


def _no_grid_cells(voronoi: Any, gridded: Any) -> Optional[Finding]:
    if len(voronoi) > 0 and len(gridded) == 0:
        return Finding(
            'no_gridded_cells',
            'The voronoi areas were generated but no gridded Target Area cells were. The buildings or grid '
            'layers for these settlements may be missing.',
            False, {'voronoi': len(voronoi), 'gridded': 0})
    return None


# ---- the buffer-based generator (planned list only) --------------------------------------------------

def validate_buffer_input(planned: Any) -> Report:
    """Check the planned settlement list the buffer Target Area is about to be drawn around."""
    report = Report(BUFFER_TOOL)
    empty = require_non_empty(planned, 'The planned settlement list', code='empty_planned_list',
                              message='The planned settlement list has no rows, so there is nothing to generate.')
    report.add(empty)
    if empty is not None:
        return report.raise_if_fatal()

    report.add(
        require_crs(planned, 'The planned settlement list'),
        _coordinates(planned, 'the planned list', what_happens='no buffer is drawn for them'),
    )
    return report.raise_if_fatal()


def check_buffer_output(report: Report, voronoi: Any, gridded: Any, *, rows_expected: int) -> Report:
    """Add warnings about the finished buffer Target Area. `rows_expected` is the number of planned
    settlements with a usable location."""
    report.add(
        row_count_ratio(len(voronoi), rows_expected, 'The buffer Target Area', 'the planned settlements with a location',
                        min_ratio=MIN_RESULT_SHARE, code='settlements_missing'),
        _no_grid_cells(voronoi, gridded),
    )
    report.log()
    return report


def usable_rows(frame: Any) -> int:
    """How many rows of `frame` have a usable location (all rows when the geometry cannot be judged)."""
    found = _unusable_locations(frame)
    return len(frame) if found is None else int((~found[0]).sum())
