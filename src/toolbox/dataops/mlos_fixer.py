"""Data checks for the MLoS fixer (PATCH /qc/fixer).

The fixer can shift points that sit too close together, give records with no valid global id a new one, and fill in
the take-off point of each ward. What each needs, and what it can leave undone without saying so:

  * shifting points reads the columns named exactly `latitude` and `longitude`. Without them the run stops with a
    bare KeyError; with text in them, or with no record that has a location, the projection or the nearest-neighbour
    search stops it;
  * a location outside valid latitude/longitude (or 0,0) is moved to nowhere useful, so it is worth saying;
  * filling take-off points needs a ward column and a take-off point column (the run stops without either). A ward
    whose records name no take-off point, or more than one, is left as it is;
  * the fixer changes records and must give back as many as it was given; and when asked to give new global ids, no
    id may remain missing or repeated;
  * asking for no fix at all returns the file unchanged, which is almost certainly a mistake.

Only what would stop the run is refused; everything else is a warning. The column lookups are the tool's own
(get_admin_col, find_column), imported lazily so this module can be tested without the spatial libraries; tests pass
`find_ward_column` and `find_column` instead.
"""
from __future__ import annotations

from typing import Callable, Optional

import pandas as pd

from toolbox.dataops.checks import Finding, Report, require_non_empty, row_count_ratio

TOOL = 'mlos_fixer'
NAMES_SHOWN = 6


def _default_ward_finder(data: pd.DataFrame) -> Optional[str]:
    from toolbox.mlos import get_admin_col
    try:
        return get_admin_col(data, 'ward', 'ignore')
    except Exception:
        return None


def _default_column_finder(data: pd.DataFrame, name: str) -> Optional[str]:
    from toolbox.tools import find_column
    try:
        return find_column(data, name, error='ignore')
    except Exception:
        return None


def validate_input(
    data: pd.DataFrame,
    *,
    shift_points: bool = False,
    set_global_id: bool = False,
    populate_takeoff: bool = False,
    find_ward_column: Optional[Callable[[pd.DataFrame], Optional[str]]] = None,
    find_column: Optional[Callable[[pd.DataFrame, str], Optional[str]]] = None,
) -> Report:
    """Check the MLoS file and the fixes chosen. Raises DataContractError for what would stop the run; returns a
    Report holding the warnings otherwise."""
    find_ward_column = find_ward_column or _default_ward_finder
    find_column = find_column or _default_column_finder
    report = Report(TOOL)

    empty = require_non_empty(data, 'The MLoS file', code='empty_mlos',
                              message='The MLoS file has no rows, so there is nothing to fix.')
    report.add(empty)
    if empty is not None:
        return report.raise_if_fatal()

    if not (shift_points or set_global_id or populate_takeoff):
        report.add(Finding(
            'no_fix_selected',
            'No fix was selected (shift points, set global id, populate take-off), so the file comes back unchanged.',
            False, {}))

    if shift_points:
        report.add(_coordinates(data))
    if populate_takeoff:
        report.add(_takeoff(data, find_ward_column, find_column))
    return report.raise_if_fatal()


def _coordinates(data: pd.DataFrame) -> Optional[Finding]:
    missing = [c for c in ('latitude', 'longitude') if c not in data.columns]
    if missing:
        return Finding(
            'no_coordinate_columns',
            f"Shifting points needs columns named exactly 'latitude' and 'longitude'; "
            f"{', '.join(repr(c) for c in missing)} {'is' if len(missing) == 1 else 'are'} not in the file. "
            'Rename the coordinate columns, then run the fix again.', True,
            {'missing': missing, 'columns_found': [str(c) for c in list(data.columns)[:40]]})

    lat = pd.to_numeric(data['latitude'], errors='coerce')
    lon = pd.to_numeric(data['longitude'], errors='coerce')
    typed = data['latitude'].notna() | data['longitude'].notna()
    garbled = typed & (lat.isna() | lon.isna())
    if garbled.any():
        return Finding(
            'non_numeric_coordinates',
            f"{int(garbled.sum()):,} record(s) have a latitude or longitude that is not a number (or only one of the "
            'two is filled in). Shifting points needs numeric decimal degrees: correct or clear those values.',
            True, {'rows': int(garbled.sum())})
    located = lat.notna() & lon.notna()
    if not located.any():
        return Finding(
            'no_located_records',
            'No record has a latitude and longitude, so there is nothing to shift.', True, {'rows': len(data)})

    bad = located & (~lat.between(-90, 90) | ~lon.between(-180, 180) | (lat.eq(0) & lon.eq(0)))
    if bad.any():
        return Finding(
            'impossible_coordinates',
            f"{int(bad.sum()):,} record(s) have a location outside valid latitude/longitude (or 0,0). They are "
            'treated like any other point when shifting, so they will be moved to nowhere useful: correct them first.',
            False, {'rows': int(bad.sum())})
    return None


def _takeoff(data, find_ward_column, find_column) -> Optional[Finding | list]:
    ward = find_ward_column(data)
    takeoff = find_column(data, 'take_off_point')
    findings = []
    if ward not in data.columns:
        findings.append(Finding(
            'no_ward_column',
            'Populating take-off points works ward by ward, but no ward column was found in the file.', True, {}))
    if takeoff not in data.columns:
        findings.append(Finding(
            'no_takeoff_column',
            'Populating take-off points needs a take-off point column, but none was found in the file.', True, {}))
    if findings:
        return findings

    groups = data.groupby(ward, dropna=False)[takeoff].agg(lambda s: s.dropna().nunique())
    none_named = int((groups == 0).sum())
    several = int((groups > 1).sum())
    if none_named or several:
        parts = []
        if none_named:
            parts.append(f'{none_named:,} ward(s) name no take-off point')
        if several:
            parts.append(f'{several:,} ward(s) name more than one')
        return Finding(
            'takeoff_not_fillable',
            f"{' and '.join(parts)}; those wards are left as they are (a take-off point is only filled in when the "
            'ward names exactly one).', False,
            {'wards_without': none_named, 'wards_with_several': several, 'wards': int(len(groups))})
    return None


def check_output(report: Report, result: pd.DataFrame, rows_in: int, *, set_global_id: bool = False,
                 guid_column: Optional[str] = None) -> Report:
    """Add warnings about the fixed table. `guid_column` is the global id column in the result, when there is one."""
    report.add(row_count_ratio(len(result), rows_in, 'The fixed MLoS', 'the MLoS file', min_ratio=1.0, max_ratio=1.0))
    if set_global_id and guid_column and guid_column in result.columns:
        ids = result[guid_column]
        missing, repeated = int(ids.isna().sum()), int(ids.dropna().duplicated().sum())
        if missing or repeated:
            report.add(Finding(
                'global_ids_not_fixed',
                f"After fixing, {missing:,} record(s) still have no global id and {repeated:,} repeat another "
                f"record's id in '{guid_column}'.", False, {'missing': missing, 'repeated': repeated}))
    report.log()
    return report
