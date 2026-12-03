"""Reading and checking a digitized micro plan (DIP) before it is standardized (POST /microplan/standardize).

Standardizing rewrites two columns of the DIP the way the validator reads them:

  * the activity day column ("day 1 & 3", "1,3", "Day 1/3") becomes "Day 1, 3": every digit written is a day, kept
    once, in order (a campaign of any length: there is no limit to days 1 to 4);
  * the team code column ("12/13", "12_13", 7) becomes a three-digit code ("007"), with the teams of a settlement
    that lists several ("12;13") either split onto a row each or kept together, joined by ";".

The pieces that read a cell live here, with only pandas, so the route's check and the tool (dip_tools.standardize_dip)
read a file the same way and both can be tested without the spatial libraries.

What the check refuses, because there is nothing to standardize: an empty file, a day or team column that is not in the
file, or the same column chosen for both. Nothing a row holds stops the run. A row that breaks a rule is standardized
as far as it can be, kept, and listed on the review sheet of the result (see qc_issues), and the check only warns:
rows with neither a day nor a team (left out of the standardized rows); day entries with no digit (left blank); numbers
of two digits, read digit by digit as the validator reads them; rows with a team but no day, or a day but no team; team
codes that are not numbers; team codes above 999 that cannot be split (kept as written); settlements with several teams (split onto rows); and missing LGA and Ward columns (no
unique_team_code is added).

A cell holding 0 ('0', '0.0') is a blank cell: a day or team of 0 is no day or team, so a row with 0 in both is left out
and never becomes 'Day 0' or team '000'. A whole number written with decimals ('12.0', '5.00') is the integer ('012',
'005'); a number with other decimals ('12.5') is not a team code.

A team code written with letters around its number ('HH008', 'HH011', '099B') is read as the number ('008', '011',
'099'): the letters, before or after the number, are not part of the code and are discarded without a review. Two
prefixes are known:

  * 'H2H' (house to house) is dropped, however it is written ('H2H12', 'h2h 12', 'H2H-12' are all '012'): H2H teams are
    the norm, so the number alone is the code;
  * 'SP' (Special Team) and 'FP' (Fixed Post) are part of the code and kept, in capitals, with the number padded to
    three digits ('SP03' is 'SP003', 'fp 7' is 'FP007'). They are valid team codes: not reviewed, not warned about.

A team code is up to three digits. One above 999 with an even number of digits is read as two codes written together
('123456' is '123' and '456', '1234' is '012' and '034'); with an odd number of digits ('12345') it is kept as written and
reviewed. Letters between numbers separate them too ('HH123HH456' is '123' and '456'). A code split that way is not an
issue: it is not on the review sheet and the check does not warn about it.

The column lookups are the tool's own, imported lazily; tests pass `find_*` instead.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Iterable, Optional

import pandas as pd

from toolbox.dataops.checks import Finding, Report, require_non_empty

TOOL = 'microplan_standardize'

MAX_TEAM_CODE = 999
TEAM_CODE_WIDTH = 3
TEAM_SEPARATORS = r'[;&,_/-]'
LETTER = r'[^\W\d_]'
SPECIAL_PREFIXES = ('SP', 'FP')          # Special Team, Fixed Post: kept in the code (SP03 -> SP003)
H2H_PREFIX = re.compile(rf'(?<!{LETTER})h2h[\s_\-:.]*', re.I)     # House to house: the norm, dropped (H2H12 -> 12)
SPECIAL_WRITTEN = re.compile(rf'(?<!{LETTER})(SP|FP)[\s_\-:.]*(?=\d)', re.I)   # 'sp - 03' -> 'SP03' before it is split
SPECIAL_CODE = re.compile(rf'(SP|FP)(\d+)({LETTER}*)', re.I)
EXAMPLES_SHOWN = 4
COLUMNS_SHOWN = 12
ZERO_ENTRY = re.compile(r'0+(?:\.0*)?')
WHOLE_DECIMAL = re.compile(r'(?<![\d.])(\d+)\.0*(?![\d.])')       # '12.0' and '5.' are the whole numbers 12 and 5


# ---- reading one cell -------------------------------------------------------

def entry_text(value: Any) -> Optional[str]:
    """A cell as trimmed text; None when it is blank. A whole number is written without '.0' (12.0 -> '12'). A zero
    ('0', '0.0', '000') is a blank too: a DIP with a 0 in a cell that was left empty has no day or team there."""
    if value is None:
        return None
    if not isinstance(value, str):
        try:
            if pd.isna(value):
                return None
        except (TypeError, ValueError):
            pass
        if isinstance(value, float) and value.is_integer():
            value = int(value)
    text = str(value).strip()
    return None if not text or ZERO_ENTRY.fullmatch(text) else text


def day_digits(value: Any) -> list[int]:
    """Every digit written in a day entry, read one by one, as the validator reads it. 0 is not a day: 'Day 4.0' is day 4."""
    text = entry_text(value)
    return [int(d) for d in re.findall(r'[1-9]', text)] if text else []


def standardize_day_entry(value: Any) -> Optional[str]:
    """'day 1 & 3' -> 'Day 1, 3'. Every digit written is a day, kept once, in order; None when there is none."""
    days = sorted(set(day_digits(value)))
    return f"Day {', '.join(map(str, days))}" if days else None


def joined_team_codes(code: str) -> Optional[list[str]]:
    """The two codes a too-large code is made of, or None. A code above MAX_TEAM_CODE with an even number of digits is
    read as two codes written together, each half the length ('123456' -> ['123', '456'], '1234' -> ['12', '34']),
    when each half is no more than TEAM_CODE_WIDTH (three) digits, as a team code is."""
    if not (code.isdigit() and int(code) > MAX_TEAM_CODE and len(code) % 2 == 0):
        return None
    half = len(code) // 2
    return [code[:half], code[half:]] if half <= TEAM_CODE_WIDTH else None


def without_h2h(text: str) -> str:
    """'H2H12' -> '12', 'h2h - 12/H2H 13' -> '12/13': the H2H prefix is dropped, the number is the code."""
    return H2H_PREFIX.sub('', text)


def written_team_codes(value: Any) -> list[str]:
    """The codes of a cell as separated by the person, before any too-large code is split in two. The H2H prefix is
    dropped, a whole number written with decimals is an integer ('12.0' -> '12') and an SP or FP prefix is joined to its
    number ('SP-03' -> 'SP03') so that it is not split from it."""
    text = entry_text(value)
    if not text:
        return []
    cleaned = SPECIAL_WRITTEN.sub(lambda m: m.group(1).upper(), WHOLE_DECIMAL.sub(r'\1', without_h2h(text)))
    parts = [part.strip() for part in re.split(TEAM_SEPARATORS, cleaned) if part.strip()]
    return parts if parts or cleaned == text else [text]    # 'H2H' on its own is kept as written (and reviewed)


def special_team_code(code: str) -> Optional[tuple[str, str, str]]:
    """(prefix, number, trailing letters) of a Special Team or Fixed Post code ('SP03' -> ('SP', '03', '')); None for any
    other code."""
    match = SPECIAL_CODE.fullmatch(code.strip())
    return (match.group(1).upper(), match.group(2), match.group(3)) if match else None


def _special_code(prefix: str, number: str) -> str:
    """'SP' and '3' -> 'SP003'; a number above three digits keeps them unless the extra digits are leading zeros."""
    return prefix + _fit_width(number).rjust(TEAM_CODE_WIDTH, '0')


def numbered_team_code(code: str) -> Optional[list[str]]:
    """The numbers of a team code written with letters around them or between them: 'HH008' -> ['008'], 'HH123HH456' ->
    ['123', '456'], '9o' -> ['9']. None when the code is not numbers and letters only ('0801 234 5678', '12.5', 'TBD')."""
    code = without_h2h(code)         # the '2' of 'H2H' is not a team number
    if re.fullmatch(rf'[^\d]*\d+(?:{LETTER}+\d+)*[^\d]*', code):
        return re.findall(r'\d+', code)
    return None


def team_numbers(code: str) -> list[str]:
    """The numbers of a team code (see numbered_team_code); the code as written when it is not numbered."""
    return numbered_team_code(code) or [code]


def _fit_width(number: str) -> str:
    """A number of more than three digits that is within MAX_TEAM_CODE only because of leading zeros ('0123') loses
    them, so it is a three-digit code."""
    if number.isdigit() and len(number) > TEAM_CODE_WIDTH and int(number) <= MAX_TEAM_CODE:
        return str(int(number)).rjust(TEAM_CODE_WIDTH, '0')
    return number


def team_code_parts(value: Any) -> list[str]:
    """The team codes of a cell, without padding: the letters around and between numbers are dropped ('HH008' -> '008',
    'HH123HH456' -> '123' and '456', 'H2H12' -> '12') and a code written together with another is split in two. A Special
    Team or Fixed Post code keeps its prefix and is padded here ('SP3' -> 'SP003')."""
    parts: list[str] = []
    for written in written_team_codes(value):
        special = special_team_code(written)
        if special:
            parts.append(_special_code(special[0], special[1]))
            continue
        for number in team_numbers(written):
            parts.extend(joined_team_codes(number) or [_fit_width(number)])
    return [p for p in parts if not (p.isdigit() and int(p) == 0)]       # a team 0 is no team


def split_team_codes(value: Any) -> list[str]:
    """'12/13' -> ['012', '013']; '123587' -> ['123', '587']; 'SP3' -> ['SP003']. Empty when the cell is blank."""
    return [part.rjust(TEAM_CODE_WIDTH, '0') for part in team_code_parts(value)]


def oversized_team_codes(values: Iterable[Any]) -> list[str]:
    """The distinct team codes above MAX_TEAM_CODE that cannot be split in two, in the order found."""
    found: dict[str, None] = {}
    for value in values:
        for part in team_code_parts(value):
            number = part[len(SPECIAL_PREFIXES[0]):] if special_team_code(part) else part
            if number.isdigit() and int(number) > MAX_TEAM_CODE:
                found[part] = None
    return list(found)


def qc_issues(day_value: Any, team_value: Any) -> list[tuple[str, str]]:
    """What is wrong with one row of the DIP, as (code, sentence) pairs: empty when the row is fine. The row is
    standardized as far as it can be whatever is found; these are what the person should look at."""
    day, team = entry_text(day_value), entry_text(team_value)
    if day is None and team is None:
        return [('left_out', 'No activity day and no team code, so the row is left out of the standardized rows.')]

    found: list[tuple[str, str]] = []
    if day is None:
        found.append(('no_day', 'Has a team code but no activity day.'))
    else:
        kept = standardize_day_entry(day)
        if kept is None:
            found.append(('no_day_number', f"Activity day '{day}' has no day number, so the day is left blank."))
        else:
            if re.search(r'\d{2,}', day):
                found.append(('multi_digit_day',
                              f"Activity day '{day}' has a number of two or more digits, read digit by digit as {kept}."))

    if team is None:
        found.append(('no_team', 'Has an activity day but no team code.'))
    else:
        for part in written_team_codes(team):
            special = special_team_code(part)
            if special:        # a Special Team or Fixed Post code: valid with its prefix
                number = special[1]
                if int(number) > MAX_TEAM_CODE:
                    found.append(('team_code_too_large',
                                  f"Team code '{part}' is above {MAX_TEAM_CODE:,}; it is kept as written."))
                continue
            numbers = numbered_team_code(part)
            if numbers is None:
                found.append(('team_code_not_number', f"Team code '{part}' is not a number; it is kept as written."))
                continue
            for number in numbers:
                if joined_team_codes(number):
                    continue  # two codes written together, split cleanly: nothing to review
                if int(number) > MAX_TEAM_CODE:
                    named = number if len(numbers) > 1 else part
                    found.append(('team_code_too_large',
                                  f"Team code '{named}' is above {MAX_TEAM_CODE:,} and cannot be split into two codes of "
                                  f'up to {TEAM_CODE_WIDTH} digits; it is kept as written.'))
    return found


# ---- the column lookups -----------------------------------------------------

def _default_day_finder(data: pd.DataFrame) -> Optional[str]:
    from toolbox.mlos.planfeld.microplan.dip_tools import find_day_of_activity_col
    try:
        return find_day_of_activity_col(data)
    except Exception:
        return None


def _default_team_finder(data: pd.DataFrame) -> Optional[str]:
    from toolbox.tools import find_column
    try:
        return find_column(data, 'Team', 'raise')
    except Exception:
        return None


def _default_admin_finder(data: pd.DataFrame, admin: str) -> Optional[str]:
    from toolbox.mlos import get_admin_col
    try:
        return get_admin_col(data, admin, 'ignore')
    except Exception:
        return None


def _names(items: Iterable[Any], limit: int = EXAMPLES_SHOWN) -> str:
    items = [str(i) for i in items]
    shown = ', '.join(f"'{i}'" for i in items[:limit])
    return shown + (f' and {len(items) - limit} more' if len(items) > limit else '')


def _plural(count: int, one: str, many: str) -> str:
    return f'{count:,} {one if count == 1 else many}'


# ---- the check ---------------------------------------------------------------

def validate_input(
    data: pd.DataFrame,
    day_col: Optional[str] = None,
    team_col: Optional[str] = None,
    split_teams: bool = True,
    *,
    find_day_column: Optional[Callable[[pd.DataFrame], Optional[str]]] = None,
    find_team_column: Optional[Callable[[pd.DataFrame], Optional[str]]] = None,
    find_admin_column: Optional[Callable[[pd.DataFrame, str], Optional[str]]] = None,
) -> Report:
    """Check the DIP. `day_col` and `team_col` are the columns the person chose; when one is not given the tool's own
    lookup is used. Raises DataContractError for what would stop the standardizing; returns a Report with the
    warnings otherwise."""
    find_day_column = find_day_column or _default_day_finder
    find_team_column = find_team_column or _default_team_finder
    find_admin_column = find_admin_column or _default_admin_finder
    report = Report(TOOL)

    empty = require_non_empty(data, 'The DIP file', code='empty_dip',
                              message='The DIP file has no rows, so there is nothing to standardize.')
    report.add(empty)
    if empty is not None:
        return report.raise_if_fatal()

    columns_found = f"The columns found are {_names([c for c in data.columns if isinstance(c, str)], COLUMNS_SHOWN)}."
    resolved: dict[str, Optional[str]] = {}
    for role, chosen, finder, what in (
            ('day', day_col, find_day_column, 'activity day'), ('team', team_col, find_team_column, 'team code')):
        if chosen is not None:
            column = chosen
        else:
            try:
                column = finder(data)
            except Exception:
                column = None
        resolved[role] = column
        if column is None or column not in data.columns:
            if chosen is not None:
                said = (f"The {what} column '{column}' is not in the DIP file" if str(column).strip()
                        else f'No {what} column was chosen')
                advice = f'Choose the column that holds the {what}s.'
            else:
                said = f'No {what} column could be found in the DIP file'
                advice = f'Choose the column that holds the {what}s.'
            report.add(Finding(f'missing_{role}_column', f'{said}. {columns_found} {advice}', True,
                               {'column': column, 'columns_found': [str(c) for c in list(data.columns)[:40]]}))
    report.raise_if_fatal()

    day, team = resolved['day'], resolved['team']
    if day == team:
        report.add(Finding('same_column', f"'{day}' was chosen as both the activity day column and the team code "
                           'column. Choose a different column for each.', True, {'column': day}))
        return report.raise_if_fatal()

    days = data[day].map(entry_text)
    teams = data[team].map(entry_text)
    has_day, has_team = days.notna(), teams.notna()
    if not (has_day | has_team).any():
        report.add(Finding('no_days_or_teams', f"The '{day}' and '{team}' columns are both empty, so there is nothing "
                           'to standardize. Every row is listed on the QC Review sheet.', False,
                           {'day_column': day, 'team_column': team}))

    report.add(*_soft_findings(data, days, teams, day, team, split_teams, find_admin_column))
    return report.raise_if_fatal()


def _soft_findings(data: pd.DataFrame, days: pd.Series, teams: pd.Series, day: str, team: str, split_teams: bool,
                   find_admin_column: Callable[[pd.DataFrame, str], Optional[str]]) -> list[Optional[Finding]]:
    findings: list[Optional[Finding]] = []
    has_day, has_team = days.notna(), teams.notna()

    flagged = sum(1 for d, t in zip(days, teams) if qc_issues(d, t))
    if flagged:
        findings.append(Finding(
            'rows_for_review',
            f"{_plural(flagged, 'row is', 'rows are')} listed on the QC Review sheet of the result, with what to check.",
            False, {'rows': flagged, 'total': len(data)}))

    left_out = int((~(has_day | has_team)).sum())
    if left_out:
        findings.append(Finding(
            'rows_dropped',
            f"{_plural(left_out, 'row has', 'rows have')} neither an activity day nor a team code and "
            f"{'is' if left_out == 1 else 'are'} left out.", False, {'rows': left_out, 'total': len(data)}))

    day_texts = days[has_day]
    no_number = day_texts[[not day_digits(t) for t in day_texts]]
    if len(no_number):
        findings.append(Finding(
            'days_without_numbers',
            f"{_plural(len(no_number), 'entry', 'entries')} in '{day}' ({_names(no_number.unique())}) "
            f"{'has' if len(no_number) == 1 else 'have'} no day number, so "
            f"{'it is' if len(no_number) == 1 else 'they are'} left blank.", False,
            {'column': day, 'rows': int(len(no_number)), 'examples': no_number.unique().tolist()[:10]}))

    long = day_texts[day_texts.str.contains(r'\d{2,}', regex=True)]
    if len(long):
        findings.append(Finding(
            'multi_digit_days',
            f"{_plural(len(long), 'entry', 'entries')} in '{day}' ({_names(long.unique())}) "
            f"{'holds' if len(long) == 1 else 'hold'} a number of two or more digits. Days are read digit by digit, as "
            "the validator reads them, so '12' becomes days 1 and 2. Check them in the result.", False,
            {'column': day, 'rows': int(len(long)), 'examples': long.unique().tolist()[:10]}))

    no_team = int((has_day & ~has_team).sum())
    if no_team:
        findings.append(Finding(
            'rows_without_team', f"{_plural(no_team, 'row has', 'rows have')} an activity day but no team code.",
            False, {'column': team, 'rows': no_team}))
    no_day = int((has_team & ~has_day).sum())
    if no_day:
        findings.append(Finding(
            'rows_without_day', f"{_plural(no_day, 'row has', 'rows have')} a team code but no activity day.",
            False, {'column': day, 'rows': no_day}))

    parts = [(text, p) for text in teams[has_team].unique() for p in team_code_parts(text)]
    odd = list(dict.fromkeys(p for _t, p in parts if not p.isdigit() and not special_team_code(p)))
    if odd:
        findings.append(Finding(
            'team_codes_not_numbers',
            f"{_plural(len(odd), 'team code', 'team codes')} in '{team}' ({_names(odd)}) "
            f"{'is' if len(odd) == 1 else 'are'} not a number. {'It is' if len(odd) == 1 else 'They are'} kept as written, "
            'padded to three characters.', False, {'column': team, 'codes': odd[:20]}))

    too_large = oversized_team_codes(teams[has_team])
    if too_large:
        findings.append(Finding(
            'team_codes_too_large',
            f"{_plural(len(too_large), 'team code', 'team codes')} in '{team}' ({_names(too_large)}) "
            f"{'is' if len(too_large) == 1 else 'are'} above {MAX_TEAM_CODE:,} and cannot be split into two codes of up to "
            f"{TEAM_CODE_WIDTH} digits (a phone number or a date typed in the wrong column?). "
            f"{'It is' if len(too_large) == 1 else 'They are'} kept as written.", False,
            {'column': team, 'codes': too_large[:20]}))

    lettered = [p for text in teams[has_team].unique() for p in written_team_codes(text)
                if numbered_team_code(p) is not None and not p.isdigit() and not special_team_code(p)]
    prefixed = list(dict.fromkeys(lettered))
    if prefixed:
        examples = ', '.join(f"'{p}' as {' and '.join(split_team_codes(p))}" for p in prefixed[:EXAMPLES_SHOWN])
        findings.append(Finding(
            'team_codes_with_letters',
            f"{_plural(len(prefixed), 'team code has', 'team codes have')} letters around the number ({examples}"
            f"{f' and {len(prefixed) - EXAMPLES_SHOWN} more' if len(prefixed) > EXAMPLES_SHOWN else ''}); "
            'the number is used.', False, {'column': team, 'examples': prefixed[:20]}))

    several = int((teams[has_team].map(lambda t: len(team_code_parts(t))) > 1).sum())
    if several:
        findings.append(Finding(
            'settlements_with_several_teams',
            (f"{_plural(several, 'row lists', 'rows list')} more than one team; "
             f"{'each team gets its own row, so the file has more rows than the DIP' if split_teams else 'the teams are kept together in one cell, joined by ;'}."),
            False, {'column': team, 'rows': several, 'split': split_teams}))

    if not (find_admin_column(data, 'lga') and find_admin_column(data, 'ward')):
        findings.append(Finding(
            'no_unique_team_code',
            'The LGA or the Ward column was not found, so the unique_team_code column (LGA, Ward and team) is not added.',
            False, None))
    return findings
