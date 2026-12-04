"""Data checks for the daily implementation plan route (POST /microplan, extract_daily_plan), run before the plan is expanded.

The route reads a digitized micro plan (DIP) and adds one column per campaign day ("Day 1", "Day 2", ...), with
"Yes" where the activity runs that day. It needs the activity-day column, holding text such as
"Day 1, Day 3". The person chooses that column (day_col); when none is given, the tool's own lookup for a
"Days" column is used. What a file can hold that stops it, without a message that says what to fix:

  * no such column (the chosen name is not in the file, or no "Days" column is found): the lookup raises
    "Missing column";
  * a "Days" column with no values, or only numbers: there is no text to read the days from, and the run stops
    with "max() arg is an empty sequence" or a TypeError from the regular expression;
  * a "Days" column in which no entry has a day number ("TBD", "Monday"): the same empty-sequence error;
  * a file that was already expanded (it has Day 1, Day 2 ... columns): adding them again stops the run with
    "cannot insert Day 1, already exists".

Those four are refused up front as bad input, naming the column or the columns to remove. These only warn,
because the run still gives an answer:

  * some entries have no day number: those rows get no day marked;
  * an entry with a number of two or more digits ("Day 10"): the plan is read digit by digit, so it counts as
    days 1 and 0 and the days after Day 9 are not made;
  * the largest day number is 0: no day columns are added.

The column lookup is the tool's own (find_column), imported lazily so this module can be tested without the
spatial libraries; tests pass `find_days_column` instead.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Iterable, Optional

import pandas as pd

from toolbox.dataops.checks import Finding, Report, require_non_empty

TOOL = 'microplan'

DAYS_COLUMN = 'Days'
EXAMPLES_SHOWN = 4
COLUMNS_SHOWN = 12


def _default_days_finder(data: pd.DataFrame) -> Optional[str]:
    """The column the tool itself would use for the activity days, or None when it finds none."""
    from toolbox.tools import find_column
    try:
        return find_column(data, DAYS_COLUMN, 'raise')
    except Exception:
        return None


def _names(items: Iterable[Any], limit: int = EXAMPLES_SHOWN) -> str:
    items = [str(i) for i in items]
    shown = ', '.join(f"'{i}'" for i in items[:limit])
    return shown + (f' and {len(items) - limit} more' if len(items) > limit else '')


def campaign_days(texts: pd.Series) -> int:
    """The largest day number the plan names, read the way the tool reads it: digit by digit."""
    digits = {int(d) for text in texts for d in re.findall(r'\d', text)}
    return max(digits) if digits else 0


def validate_input(
    data: pd.DataFrame,
    days_column: Optional[str] = None,
    *,
    find_days_column: Optional[Callable[[pd.DataFrame], Optional[str]]] = None,
) -> Report:
    """Check the micro plan file. `days_column` is the column the person chose for the activity days; without
    one the tool's own lookup for a "Days" column is used. Raises DataContractError for what would stop the
    expansion; returns a Report holding the warnings otherwise."""
    find_days_column = find_days_column or _default_days_finder
    report = Report(TOOL)

    empty = require_non_empty(data, 'The micro plan file', code='empty_microplan',
                              message='The micro plan file has no rows, so there are no activity days to expand.')
    report.add(empty)
    if empty is not None:
        return report.raise_if_fatal()

    chosen = days_column is not None
    if chosen:
        column = days_column
    else:
        try:
            column = find_days_column(data)
        except Exception:
            column = None
    if column is None or column not in data.columns:
        text_columns = [c for c in data.columns if isinstance(c, str)]
        found = f'The columns found are {_names(text_columns, COLUMNS_SHOWN)}.'
        if chosen:
            what = (f"The activity day column '{column}' is not in the micro plan file" if str(column).strip()
                    else 'No activity day column was chosen')
            advice = 'Choose the column that names the activity days.'
        else:
            what = f"The micro plan file has no '{DAYS_COLUMN}' column"
            advice = f"Rename the activity day column to '{DAYS_COLUMN}'."
        report.add(Finding(
            'missing_days_column',
            f'{what}, so there are no activity days to expand into Day 1, Day 2 columns. {found} {advice}', True,
            {'expected': column if chosen else DAYS_COLUMN, 'columns_found': [str(c) for c in list(data.columns)[:40]]}))
        return report.raise_if_fatal()

    values = data[column].dropna()
    if values.empty:
        report.add(Finding(
            'no_days_values',
            f"The '{column}' column is empty, so there are no activity days to expand into Day 1, Day 2 columns.",
            True, {'column': column}))
        return report.raise_if_fatal()
    if not values.map(lambda v: isinstance(v, str)).all():
        report.add(Finding(
            'days_not_text',
            f"The '{column}' column holds numbers (or numbers mixed with text). Each cell must name the days as "
            "text, for example 'Day 1, Day 3', so the days can be read from it.", True, {'column': column}))
        return report.raise_if_fatal()

    texts = values.astype(str)
    has_number = texts.str.contains(r'\d', regex=True)
    if not has_number.any():
        report.add(Finding(
            'days_without_numbers',
            f"None of the entries in '{column}' ({_names(texts.unique())}) has a day number, so there are no days "
            "to expand. Write the days as, for example, 'Day 1, Day 3'.", True,
            {'column': column, 'found': texts.unique().tolist()[:20]}))
        return report.raise_if_fatal()

    days = campaign_days(texts)
    existing = [f'Day {n}' for n in range(1, days + 1) if f'Day {n}' in data.columns]
    if existing:
        report.add(Finding(
            'day_columns_exist',
            f"The file already has {_names(existing, 3)} {'columns' if len(existing) > 1 else 'column'}, so it "
            "looks like it was expanded already. Upload the micro plan from before it was expanded, or remove "
            'the Day columns.', True, {'columns': existing}))
        return report.raise_if_fatal()

    report.add(*_soft_findings(texts, has_number, column, days))
    return report.raise_if_fatal()


def _soft_findings(texts: pd.Series, has_number: pd.Series, column: str, days: int) -> list[Optional[Finding]]:
    findings: list[Optional[Finding]] = []

    blank = int((~has_number).sum())
    if blank:
        findings.append(Finding(
            'days_without_numbers_some',
            f"{blank:,} row{'s' if blank != 1 else ''} in '{column}' "
            f"({_names(texts[~has_number].unique())}) {'have' if blank != 1 else 'has'} no day number, so "
            f"{'they get' if blank != 1 else 'it gets'} no day marked.", False,
            {'column': column, 'rows': blank, 'total': len(texts)}))

    long = texts[texts.str.contains(r'\d{2,}', regex=True)]
    if len(long):
        findings.append(Finding(
            'multi_digit_days',
            f"{len(long):,} entr{'ies' if len(long) != 1 else 'y'} in '{column}' ({_names(long.unique())}) "
            f"{'hold' if len(long) != 1 else 'holds'} a number of two or more digits. The plan is read digit by digit, so '10' counts as days 1 and 0 "
            'and no day after Day 9 is made. Check the Day columns in the result.', False,
            {'column': column, 'rows': int(len(long)), 'examples': long.unique().tolist()[:10]}))

    if days == 0:
        findings.append(Finding(
            'no_day_columns',
            f"The largest day number in '{column}' is 0, so no Day columns are added.", False, {'column': column}))
    return findings
