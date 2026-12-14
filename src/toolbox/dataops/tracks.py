"""Data checks for reading tracks, and for the Tracks compiler (POST /compiler/tracks).

Every tool that takes tracks reads them with `read_tracks()`, which keeps only the points it can use. The
compiler then clips them to the chosen states and saves them as a GeoPackage. What can go wrong:

  * the file must have latitude, longitude and speed columns (and a "GPS Timestamp" column unless the invalid
    tracks are kept). Without one, the read stops with "lat not found in MLoS data", which is neither about
    tracks nor filed as a problem with the data;
  * the timestamps must read as month/day/year hour:minute:second. Another format stops the read with a
    pandas error naming no column;
  * a point whose latitude, longitude or speed is not a decimal number (with at least two decimals) is dropped
    without a word, and so is every point at 1 m/s or more or outside 07:00-16:59 when invalid tracks are
    removed. If most of a file goes this way the result is nearly empty, and nothing says why;
  * a file with no points left, or none in the chosen states, gives a file nobody can use;
  * the tracks need a coordinate system to be clipped to a state.

What stops a run is only what would have crashed it, or what could only give a file with nothing in it, now
with a message that says what to fix. Every other finding is a warning, so it can never block someone's run.
The shares below are first guesses for the people who run the compiler to confirm.

`require_track_columns` and `filter_summary` are called from the reader itself (tracks_manager/preprocess.py),
so every tool that reads tracks gets the clear message; `validate_input` and `check_output` are the compiler's.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping, Optional, Sequence

import pandas as pd

from toolbox.dataops import thresholds
from toolbox.dataops.checks import (
    Finding, Report, max_invalid_geometries, require_crs, require_non_empty,
)
from toolbox.errors import DataContractError

TOOL = 'track_compiler'

# The key under which the reader leaves what it did to the points on the tracks table's `.attrs`.
FILTER_KEY = 'track_filter'

# A file with fewer points than this is too small for a share of it to mean anything.
MIN_POINTS_FOR_SHARES = thresholds.get('tracks.min_points_for_shares')
# Share of the points whose coordinates or speed could not be read above which it is worth saying.
UNREADABLE_ABOVE = thresholds.get('tracks.unreadable_share')
# Share of the readable points removed as invalid above which it is worth saying.
REMOVED_ABOVE = thresholds.get('tracks.removed_share')
# Share of the tracks inside the chosen states below which the states are probably the wrong ones.
FEW_IN_STATES_BELOW = thresholds.get('tracks.few_in_states_share')
# Share of the track geometries that are invalid above which it is worth saying.
INVALID_GEOMETRY_ABOVE = thresholds.get('tracks.invalid_geometry_share')

TIMESTAMP_SHAPE = 'month/day/year hour:minute:second, for example 03/27/2026 09:15:30'
INVALID_TRACKS = 'speed of 1 m/s or more, or outside 07:00-16:59'

# (what it is, the column name the reader looks for)
REQUIRED = (('latitude', 'lat'), ('longitude', 'lon'), ('speed', 'speed mps'))
TIMESTAMP = ('timestamp', 'gps timestamp')


def _lookup(find: Callable[[pd.DataFrame, str], Optional[str]]) -> Callable[[pd.DataFrame, str], Optional[str]]:
    """The reader's column lookup, turned into one that answers None when there is no match (the real one
    raises NotFoundError)."""
    from toolbox.exceptions import NotFoundError

    def look(frame: pd.DataFrame, name: str) -> Optional[str]:
        try:
            return find(frame, name)
        except NotFoundError:
            return None
    return look


def require_track_columns(
    tracks: pd.DataFrame, filtered: bool, *, find_column: Optional[Callable[[pd.DataFrame, str], Optional[str]]] = None,
) -> None:
    """Raise a DataContractError naming every column the reader needs that the tracks do not have.
    `filtered` is whether invalid tracks are being removed, which also needs the timestamp. `find_column` is the
    reader's own fuzzy column lookup (the one it is about to use, so the two always agree); it may raise
    NotFoundError or return None when there is no match."""
    if find_column is None:
        from toolbox.tools import find_column
    find = _lookup(find_column)
    wanted = REQUIRED + ((TIMESTAMP,) if filtered else ())
    missing = [(what, name) for what, name in wanted if find(tracks, name) is None]
    if not missing:
        return
    names = ', '.join(f"{what} ('{name}')" for what, name in missing)
    raise DataContractError(
        code='missing_track_columns',
        message=(f'The tracks file has no usable {names} column{"s" if len(missing) > 1 else ""}. Every track '
                 'point needs a latitude, longitude and speed' +
                 (", and a 'GPS Timestamp' so that invalid tracks can be removed (or switch the removal off)." if filtered else '.')),
        details={'tool': TOOL, 'missing': [name for _, name in missing],
                 'columns_found': [str(c) for c in list(tracks.columns)[:40]]})


def unreadable_timestamps(column: Any, time_format: str, error: Exception) -> DataContractError:
    """The error for a timestamp column the reader could not parse."""
    return DataContractError(
        code='unreadable_timestamps',
        message=(f"The times in '{column}' could not be read. They must look like {TIMESTAMP_SHAPE} (the same "
                 'form on every row). Re-export the tracks, or switch off the removal of invalid tracks if the '
                 'file has already been filtered.'),
        details={'tool': TOOL, 'column': str(column), 'format': time_format, 'error': str(error)[:300]})


def filter_summary(rows_read: int, rows_readable: int, rows_kept: int, filtered: bool) -> dict[str, Any]:
    """What the reader did to the points, to be kept on the tracks table's `.attrs[FILTER_KEY]`."""
    return {'read': int(rows_read), 'readable': int(rows_readable), 'kept': int(rows_kept), 'filtered': bool(filtered)}


def _pct(share: float) -> str:
    return f'{share * 100:.0f}%'


def _empty_message(summary: Mapping[str, Any], apply_filter: bool) -> str:
    read = summary.get('read')
    readable = summary.get('readable')
    start = 'No usable track points are left'
    if read:
        start += f' (the file had {read:,})'
    if readable is None:
        return (f'{start}. Points with an unreadable latitude, longitude or speed are left out, and so are points '
                f'with a {INVALID_TRACKS} unless invalid tracks are kept. Check the file.')
    if readable == 0 or not apply_filter:
        return (f'{start}: none has a latitude, longitude and speed that can be read as decimal numbers with at '
                'least two decimal places. Check the columns.')
    return (f'{start}: every readable point was removed as invalid ({INVALID_TRACKS}). If the file has '
            "already been filtered, switch off 'remove invalid tracks'; otherwise check the times and speeds.")


def validate_input(tracks: pd.DataFrame, states: Optional[Sequence[Any]] = None, apply_filter: bool = True) -> Report:
    """Check the tracks the compiler is about to clip and save (they have been read and filtered already).
    Raises DataContractError for what would crash it or give an empty file; returns a Report of warnings."""
    report = Report(TOOL)
    summary = getattr(tracks, 'attrs', {}).get(FILTER_KEY) or {}

    empty = require_non_empty(tracks, 'The tracks file', code='no_valid_tracks', message=_empty_message(summary, apply_filter))
    report.add(empty)
    if empty is not None:
        return report.raise_if_fatal()

    crs = require_crs(tracks, 'The tracks file', fatal=bool(states))
    if crs is not None and crs.fatal:
        crs.message += ' It cannot be clipped to a state without one.'
    report.add(crs, max_invalid_geometries(tracks, 'tracks', warn_above=INVALID_GEOMETRY_ABOVE, fail_above=None), *_filter_findings(summary, apply_filter))
    return report.raise_if_fatal()


def _filter_findings(summary: Mapping[str, Any], apply_filter: bool) -> list[Optional[Finding]]:
    read, readable, kept = summary.get('read'), summary.get('readable'), summary.get('kept')
    if not read or readable is None or kept is None:
        return []
    found: list[Optional[Finding]] = []
    unreadable = read - readable
    if read >= MIN_POINTS_FOR_SHARES and unreadable / read > UNREADABLE_ABOVE:
        found.append(Finding(
            'unreadable_track_points',
            f'{_pct(unreadable / read)} of the track points ({unreadable:,} of {read:,}) have a latitude, longitude '
            'or speed that could not be read as a decimal number (it needs at least two decimal places, such as '
            '0.00), so they were left out.',
            False, {'read': read, 'unreadable': unreadable}))
    removed = readable - kept
    if apply_filter and readable >= MIN_POINTS_FOR_SHARES and removed / readable > REMOVED_ABOVE:
        found.append(Finding(
            'most_tracks_removed',
            f'{_pct(removed / readable)} of the readable track points ({removed:,} of {readable:,}) were removed as '
            f"invalid ({INVALID_TRACKS}). If the file has already been filtered, switch off 'remove invalid tracks'.",
            False, {'readable': readable, 'removed': removed}))
    return found


def check_output(report: Report, counts: Mapping[str, int], states: Optional[Sequence[Any]] = None) -> Report:
    """Add warnings about the clipped tracks to `report`. `counts` is what the packaging counted: `read` (the
    tracks it was given) and `clipped` (those inside the chosen states; the same as `read` when none were
    chosen)."""
    read, clipped = counts.get('read', 0), counts.get('clipped', 0)
    if states and read >= MIN_POINTS_FOR_SHARES and clipped / read < FEW_IN_STATES_BELOW:
        names = ', '.join(str(getattr(s, 'value', s)) for s in states)
        report.add(Finding(
            'few_tracks_in_states',
            f'Only {clipped:,} of {read:,} tracks ({clipped / read * 100:.1f}%) fall inside {names}. '
            'Check that those are the right states for this file.',
            False, {'read': read, 'clipped': clipped, 'states': [str(getattr(s, "value", s)) for s in states]}))
    report.log()
    return report
