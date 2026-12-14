"""Data checks for the time spent analysis (POST /reports/timespent).

The analysis takes the tracks of ONE day, works out for each team how long it was out (last track minus first)
and counts the teams in hour bands. What the upload, or the parameters, can contain that stops it, or spoils it,
without a message that says what to fix:

  * the tracks are read as they are (not as every other tracks tool reads them), so the time column must already
    be called "timestamp" and read as dates and times. A file with "GPS Timestamp" (or one read as text) stops the
    run with a KeyError, or "Can only use .dt accessor";
  * the team code column is found by name; without one the run stops with "team code not found in MLoS data";
  * the day defaults to today, and a day with no tracks (very often today) stops the run with
    "max() arg is an empty sequence". A date that is not an ISO date stops it with a ValueError;
  * the interval must be a whole number of hours of at least 1 (0 stops the run with "range() arg 3 must not be
    zero");
  * tracks with no team code are left out of every band without a word;
  * the bands stop before the last full hour, so the teams that were out the longest (as long as the longest
    team, rounded) are in no band at all, and the counts add up to fewer teams than there were.

What stops a run is only what would have crashed it anyway, now with a message that says what to fix. Every
other finding is a warning, so it can never block someone's run. BLANK_TEAM_SHARE is a first guess for the tool
owners to confirm.

The column lookup is the tool's own (find_column), imported lazily so this module can be tested without the
spatial libraries; tests pass `find_column` instead.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Optional

import pandas as pd

from toolbox.dataops import thresholds
from toolbox.dataops.checks import Finding, Report, require_non_empty
from toolbox.errors import DataContractError

TOOL = 'timespent'

TIME_COLUMN = 'timestamp'
BLANK_TEAM_SHARE = thresholds.get('timespent.blank_team_share')


def _default_find_column(data: pd.DataFrame, name: str) -> Optional[str]:
    from toolbox.tools import find_column
    from toolbox.exceptions import NotFoundError
    try:
        return find_column(data, name, 'raise')
    except NotFoundError:
        return None


def parse_date(value: Any) -> Optional[datetime]:
    """The day the person asked for as a datetime (None when they did not ask for one). Raises a DataContractError
    saying what is wrong with a date that is not an ISO date."""
    if value is None or value == '':
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).strip())
    except ValueError:
        raise DataContractError(
            code='invalid_date',
            message=f"'{value}' is not a date the analysis can read. Use the form YYYY-MM-DD, for example 2026-10-24.",
            details={'tool': TOOL, 'value': str(value)})


def _day_tracks(tracks: pd.DataFrame, day: datetime) -> pd.DataFrame:
    return tracks.loc[tracks[TIME_COLUMN].dt.date == day.date()]


def validate_input(
    tracks: pd.DataFrame, day: datetime, interval_hr: int, *, find_column: Optional[Callable[[pd.DataFrame, str], Optional[str]]] = None,
) -> Report:
    """Check the tracks and the parameters before the analysis runs. Raises DataContractError for what would
    stop it; returns a Report holding the warnings otherwise."""
    find_column = find_column or _default_find_column
    report = Report(TOOL)

    empty = require_non_empty(tracks, 'The tracks file', code='empty_tracks',
                              message='The tracks file has no rows, so there is nothing to analyse.')
    report.add(empty)
    if empty is not None:
        return report.raise_if_fatal()

    if not isinstance(interval_hr, int) or interval_hr < 1:
        report.add(Finding(
            'invalid_interval', f'The interval must be a whole number of hours of at least 1 (it is {interval_hr}).',
            True, {'interval_hr': interval_hr}))

    if TIME_COLUMN not in tracks.columns:
        similar = [c for c in tracks.columns if 'time' in str(c).lower()]
        hint = f" It has {', '.join(repr(str(c)) for c in similar[:3])}; rename the column to 'timestamp'." if similar else ''
        report.add(Finding(
            'missing_timestamp',
            f"The tracks file has no 'timestamp' column. The analysis reads the tracks as they are, so the time of "
            f'each track must be in a column with exactly that name.{hint}', True,
            {'columns_found': [str(c) for c in list(tracks.columns)[:40]]}))
    elif not pd.api.types.is_datetime64_any_dtype(tracks[TIME_COLUMN]):
        report.add(Finding(
            'timestamp_not_datetime',
            "The 'timestamp' column is not read as dates and times (it is text or numbers), so the tracks cannot be "
            'picked out by day. Save the times as real date-times (for example 2026-10-24 09:15:30).', True,
            {'dtype': str(tracks[TIME_COLUMN].dtype)}))
    team = find_column(tracks, 'team code')
    if team is None:
        report.add(Finding(
            'missing_team_code',
            "The tracks file has no 'team code' column, which the teams are counted by.", True,
            {'columns_found': [str(c) for c in list(tracks.columns)[:40]]}))
    report.raise_if_fatal()

    on_day = _day_tracks(tracks, day)
    if on_day.empty:
        times = tracks[TIME_COLUMN].dropna()
        span = (f" The file has tracks from {times.min().date()} to {times.max().date()}."
                if len(times) else ' None of its tracks has a time.')
        report.add(Finding(
            'no_tracks_on_date', f'There are no tracks on {day.date()}.{span} Choose a date inside that range.', True,
            {'date': str(day.date())}))
        return report.raise_if_fatal()

    blank = on_day[team].isna() | on_day[team].astype(str).str.strip().eq('')
    share = float(blank.mean())
    if share > BLANK_TEAM_SHARE:
        report.add(Finding(
            'blank_team_codes',
            f'{share * 100:.0f}% of the tracks on {day.date()} ({int(blank.sum()):,} of {len(on_day):,}) have no team '
            'code, so they are left out of every band.', False,
            {'blank': int(blank.sum()), 'total': len(on_day), 'share': round(share, 4)}))
    return report.raise_if_fatal()


def count_teams(tracks: pd.DataFrame, day: datetime, *, find_column: Optional[Callable[[pd.DataFrame, str], Optional[str]]] = None) -> int:
    """How many teams (distinct, non-blank team codes) have tracks on the day."""
    find_column = find_column or _default_find_column
    team = find_column(tracks, 'team code')
    if team is None or TIME_COLUMN not in tracks.columns:
        return 0
    return int(_day_tracks(tracks, day)[team].dropna().nunique())


def check_output(report: Report, result: Any, teams: int) -> Report:
    """Add a warning when the table does not count every team. `result` is what the analysis returned (only a
    table can be added up) and `teams` is count_teams()."""
    if isinstance(result, pd.DataFrame) and 'duration' in result.columns and teams > 0:
        counted = int(result['duration'].sum())
        if counted < teams:
            left = teams - counted
            report.add(Finding(
                'teams_not_in_a_band',
                f"The bands count {counted:,} of the {teams:,} teams: {left:,} {'team' if left == 1 else 'teams'} "
                'that worked the longest fall after the last band and are not counted.', False,
                {'counted': counted, 'teams': teams}))
    report.log()
    return report
