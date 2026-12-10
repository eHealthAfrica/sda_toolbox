"""Data checks for the DIP generator and validator (POST /dip/generator, POST /dip/validator).

Both prepare the digitized micro plan (DIP) the same way, and the validator, and the generator when asked to
validate, also merge it with the team allocation. What the files can contain that stops them, or quietly spoils the
result:

  * the DIP must have state, LGA, ward and settlement name columns, a team column and an activity day column. Without
    one the run stops with a bare "could not be detected" or "No Column Matches Day of Activity";
  * a team code above 10,000 stops the run ("Invalid Team Codes"), and as a number it stops it with a Python error
    instead, because the message tries to join numbers as text;
  * a row with a day but no team code becomes a team called "nan"; a row with a team but no day is left out of every
    day of the team's plan;
  * the validator needs the team allocation (the generator needs it only when asked to validate). It must have an
    'H2H Teams' column of numbers, and LGA and ward name columns. A ward in the DIP that is not in the allocation
    (usually spelled differently) has no team range to be tested against; a ward listed twice in the allocation
    doubles its DIP rows;
  * every team of the DIP should get a PDF.

Only what would stop the run is refused; everything else is a warning. The lookups are the tool's own (get_admin_col,
find_column, find_day_of_activity_col), imported lazily so this module can be tested without the spatial libraries;
tests pass finders instead.
"""
from __future__ import annotations

from typing import Callable, Mapping, Optional

import pandas as pd

from toolbox.dataops.checks import Finding, Report, require_non_empty

TOOL = 'dip_plan'
ADMIN_FIELDS = ('state', 'lga', 'ward', 'settlement')
_FIELD_NAMES = {'state': 'state', 'lga': 'LGA', 'ward': 'ward', 'settlement': 'settlement name'}
MAX_TEAM_CODE = 10000
NAMES_SHOWN = 6
ALLOCATION_TEAMS = 'H2H Teams'


def _default_admin_finder(data: pd.DataFrame) -> Mapping[str, Optional[str]]:
    from toolbox.mlos import get_admin_col
    found: dict[str, Optional[str]] = {}
    for field in ADMIN_FIELDS:
        try:
            found[field] = get_admin_col(data, field, 'ignore')
        except Exception:
            found[field] = None
    return found


def _default_team_finder(data: pd.DataFrame) -> Optional[str]:
    from toolbox.tools import find_column
    try:
        return find_column(data, 'Team', 'ignore')
    except Exception:
        return None


def _default_day_finder(data: pd.DataFrame) -> Optional[str]:
    import re
    return next((c for c in data.columns if isinstance(c, str) and re.search(r'\bDay\b', c, re.IGNORECASE)), None)


def _names(items, limit: int = NAMES_SHOWN) -> str:
    items = [str(i) for i in items]
    return ', '.join(items[:limit]) + (f' and {len(items) - limit} more' if len(items) > limit else '')


def _ward_key(lga, ward) -> str:
    return f'{lga}{ward}'


def validate_input(
    dip: pd.DataFrame,
    allocation: Optional[pd.DataFrame] = None,
    *,
    need_allocation: bool = False,
    find_admin_cols: Optional[Callable[[pd.DataFrame], Mapping[str, Optional[str]]]] = None,
    find_team_col: Optional[Callable[[pd.DataFrame], Optional[str]]] = None,
    find_day_col: Optional[Callable[[pd.DataFrame], Optional[str]]] = None,
) -> Report:
    """Check the DIP and, when given, the team allocation. `need_allocation` is True for the validator and for the
    generator when it is asked to validate. Raises DataContractError for what would stop the run; returns a Report
    holding the warnings otherwise."""
    find_admin_cols = find_admin_cols or _default_admin_finder
    find_team_col = find_team_col or _default_team_finder
    find_day_col = find_day_col or _default_day_finder
    report = Report(TOOL)

    empty = require_non_empty(dip, 'The DIP file', code='empty_dip',
                              message='The DIP file has no rows, so there is no plan to build.')
    report.add(empty)
    if empty is not None:
        return report.raise_if_fatal()

    try:
        found = dict(find_admin_cols(dip) or {})
    except Exception:
        found = {}
    admin = {f: found.get(f) for f in ADMIN_FIELDS}
    missing = [f for f in ADMIN_FIELDS if admin[f] not in dip.columns]
    if missing:
        report.add(Finding(
            'missing_admin_columns',
            f"The DIP file has no usable {', '.join(_FIELD_NAMES[f] for f in missing)} "
            f"column{'s' if len(missing) > 1 else ''}. The plan is built per LGA, ward and settlement.", True,
            {'missing': missing, 'columns_found': [str(c) for c in list(dip.columns)[:40]]}))
    try:
        team = find_team_col(dip)
    except Exception:
        team = None
    if team not in dip.columns:
        report.add(Finding('no_team_column', "The DIP file has no team column (a column with 'Team' in its name).",
                           True, {}))
    try:
        day = find_day_col(dip)
    except Exception:
        day = None
    if day not in dip.columns:
        report.add(Finding('no_day_column', "The DIP file has no activity day column (a column with 'Day' in its "
                                            'name).', True, {}))
    if need_allocation:
        report.add(_allocation_findings(allocation, find_admin_cols))
    report.raise_if_fatal()

    report.add(_team_findings(dip, team, day))
    if need_allocation and allocation is not None:
        report.add(_ward_findings(dip, admin, allocation, find_admin_cols))
    return report.raise_if_fatal()


def _allocation_findings(allocation, find_admin_cols) -> list[Finding]:
    if allocation is None:
        return [Finding('no_team_allocation',
                        'This needs the team allocation file (LGA, ward and H2H teams), but none was uploaded.', True, {})]
    if len(allocation) == 0:
        return [Finding('empty_team_allocation', 'The team allocation file has no rows.', True, {})]
    problems = []
    if ALLOCATION_TEAMS not in allocation.columns:
        problems.append(Finding(
            'no_h2h_teams',
            f"The team allocation file has no '{ALLOCATION_TEAMS}' column holding the number of teams of each ward.",
            True, {'columns_found': [str(c) for c in list(allocation.columns)[:40]]}))
    elif not pd.to_numeric(allocation[ALLOCATION_TEAMS], errors='coerce').notna().all():
        problems.append(Finding(
            'h2h_teams_not_numbers',
            f"The '{ALLOCATION_TEAMS}' column of the team allocation file must hold a number for every ward; some "
            'cells are blank or text.', True, {}))
    found = dict(find_admin_cols(allocation) or {})
    absent = [f for f in ('lga', 'ward') if found.get(f) not in allocation.columns]
    if absent:
        problems.append(Finding(
            'allocation_admin_columns',
            f"The team allocation file has no usable {' and '.join(_FIELD_NAMES[f] for f in absent)} column.", True,
            {'missing': absent}))
    return problems


def _team_findings(dip: pd.DataFrame, team: str, day: str) -> list[Optional[Finding]]:
    codes = dip[team]
    numbers = pd.to_numeric(codes, errors='coerce')
    too_big = numbers[numbers > MAX_TEAM_CODE]
    findings: list[Optional[Finding]] = []
    if len(too_big):
        shown = sorted({str(v) for v in codes[too_big.index].astype(str)})
        findings.append(Finding(
            'team_codes_too_large',
            f"{len(too_big):,} team code(s) are above {MAX_TEAM_CODE:,} ({_names(shown)}), which the plan does not "
            'accept. A code with several teams written together should be separated, for example 12/13 or 12;13.',
            True, {'rows': int(len(too_big)), 'codes': shown[:20]}))
    no_team = codes.isna() & dip[day].notna()
    if no_team.any():
        findings.append(Finding(
            'days_without_team',
            f'{int(no_team.sum()):,} row(s) have an activity day but no team code and become a team called "nan".',
            False, {'rows': int(no_team.sum())}))
    no_day = codes.notna() & dip[day].isna()
    if no_day.any():
        findings.append(Finding(
            'team_without_days',
            f'{int(no_day.sum()):,} row(s) have a team code but no activity day, so they appear on none of the '
            "team's days.", False, {'rows': int(no_day.sum())}))
    return findings


def _ward_findings(dip, admin, allocation, find_admin_cols) -> list[Optional[Finding]]:
    found = dict(find_admin_cols(allocation) or {})
    a_lga, a_ward = found['lga'], found['ward']
    allocated = [_ward_key(lga, ward) for lga, ward in zip(allocation[a_lga], allocation[a_ward])]
    dip_wards = dict.fromkeys(_ward_key(lga, ward) for lga, ward in zip(dip[admin['lga']], dip[admin['ward']]))
    findings: list[Optional[Finding]] = []
    unallocated = [w for w in dip_wards if w not in set(allocated)]
    if unallocated:
        findings.append(Finding(
            'wards_not_allocated',
            f"{len(unallocated):,} ward(s) of the DIP are not in the team allocation ({_names(unallocated)}), "
            'usually because the LGA or ward is spelled differently. Their team codes cannot be tested against a team '
            'range.', False, {'wards': unallocated[:20], 'count': len(unallocated)}))
    repeated = sorted({w for w in allocated if allocated.count(w) > 1}) if len(allocated) < 5000 else []
    if repeated:
        findings.append(Finding(
            'wards_repeated_in_allocation',
            f"{len(repeated):,} ward(s) are listed more than once in the team allocation ({_names(repeated)}), so "
            'each of their DIP rows is repeated.', False, {'wards': repeated[:20]}))
    return findings


def check_generator_output(report: Report, results: Mapping[str, pd.DataFrame], pdfs: list) -> Report:
    """Warn when the PDFs are not one per team. `results['dip']` is the prepared DIP; `pdfs` the files made."""
    dip = results.get('dip')
    if dip is not None and 'unique_team_code' in dip.columns:
        teams = int(dip['unique_team_code'].nunique())
        if len(pdfs) != teams:
            report.add(Finding(
                'team_pdf_count',
                f'{teams:,} teams are in the plan but {len(pdfs):,} DIP PDFs were made.', False,
                {'teams': teams, 'pdfs': len(pdfs)}))
    report.log()
    return report
