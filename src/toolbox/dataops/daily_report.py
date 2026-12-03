"""Data checks for the campaign daily report (POST /reports/daily), run before any chart is drawn.

The report draws, for every state, a pie chart and an LGA bar chart of the settlement coverage, once for the
campaign day and once cumulatively. What a settlement list can contain that stops it, or spoils it, without a
message that says what to fix:

  * the campaign day column must be named with its day number ("day_6", "Day 6"): the number titles every chart.
    A name without a digit (the form's own hint says "Visitation") stops the run with a Python AttributeError;
  * a settlement with no state (or one that is not a state name) cannot be placed in a chart, and the run stops
    with a validation error from the chart model;
  * the coverage column must hold the coverage categories (Fully Covered, Partially Covered, Poorly Covered,
    No Coverage). Values spelled another way are left out of the charts without a word; when none match, there is
    nothing to draw. A column that mixes numbers and text cannot even be sorted;
  * a day column with no values gives empty daily charts; a settlement with no LGA is left out of the LGA charts.

The first three are refused up front as bad input, with the column or rows to fix. The last two only warn, so
they can never block someone's run.

The column lookup is the tool's own (get_admin_col), imported lazily so this module can be tested without the
spatial libraries; tests pass `find_admin_cols` and `known_values` instead.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Iterable, Mapping, Optional

import pandas as pd

from toolbox.dataops.checks import Finding, Report, require_columns, require_non_empty

TOOL = 'daily_report'

ADMIN_FIELDS = ('state', 'lga', 'ward', 'settlement')
_FIELD_NAMES = {'state': 'state', 'lga': 'LGA', 'ward': 'ward', 'settlement': 'settlement name'}
EXAMPLES_SHOWN = 6


def _default_admin_finder(data: pd.DataFrame) -> Mapping[str, Optional[str]]:
    from toolbox.mlos import get_admin_col
    return {field: get_admin_col(data, field, 'ignore') for field in ADMIN_FIELDS}


def _default_known_values() -> list[str]:
    from toolbox.reporting.prep import SCHEME_ORDER
    return list(SCHEME_ORDER['COVERAGE'])


def _is_text(value: Any) -> bool:
    return isinstance(value, str)


def _names(items: Iterable[Any], limit: int = EXAMPLES_SHOWN) -> str:
    items = [str(i) for i in items]
    shown = ', '.join(items[:limit])
    return shown + (f' and {len(items) - limit} more' if len(items) > limit else '')


def validate_input(
    data: pd.DataFrame,
    campaign_day_col: str,
    coverage_col: str,
    *,
    find_admin_cols: Optional[Callable[[pd.DataFrame], Mapping[str, Optional[str]]]] = None,
    known_values: Optional[list[str]] = None,
) -> Report:
    """Check the settlement list and the two column names the person typed. Raises DataContractError for what
    would stop the report; returns a Report holding the warnings otherwise."""
    find_admin_cols = find_admin_cols or _default_admin_finder
    report = Report(TOOL)

    empty = require_non_empty(data, 'The settlement list', code='empty_settlements',
                              message='The settlement list has no rows, so there is nothing to report on.')
    report.add(empty)
    if empty is not None:
        return report.raise_if_fatal()

    missing = require_columns(data, [campaign_day_col, coverage_col], 'The settlement list')
    if missing is not None:
        missing.message += ' Type the column names exactly as they are in the file.'
    report.add(missing)
    if missing is not None:
        return report.raise_if_fatal()

    if not re.search(r'\d+', str(campaign_day_col)):
        report.add(Finding(
            'campaign_day_without_number',
            f"The campaign day column '{campaign_day_col}' has no day number in its name. The number titles every "
            "chart, so the column must be named with it, for example 'day_6' or 'Day 6'. Rename the column and "
            'try again.', True, {'column': campaign_day_col}))

    try:
        found = find_admin_cols(data) or {}
    except Exception:
        found = {}
    columns = {field: found.get(field) for field in ADMIN_FIELDS}
    lacking = [field for field in ADMIN_FIELDS if columns[field] not in data.columns]
    if lacking:
        report.add(Finding(
            'missing_admin_columns',
            f"The settlement list has no usable {', '.join(_FIELD_NAMES[f] for f in lacking)} "
            f"column{'s' if len(lacking) > 1 else ''}. The charts are drawn per state and LGA, so the file needs "
            'state, LGA, ward and settlement name columns.',
            True, {'missing': lacking, 'columns_found': [str(c) for c in list(data.columns)[:40]]}))
        return report.raise_if_fatal()

    report.add(
        _states(data, columns),
        *_coverage(data, coverage_col, known_values if known_values is not None else _default_known_values()),
    )
    report.add(*_soft_findings(data, campaign_day_col, columns))
    return report.raise_if_fatal()


def _settlement_examples(data: pd.DataFrame, bad: pd.Series, columns: Mapping[str, Optional[str]]) -> str:
    names = data.loc[bad, columns['settlement']].dropna().astype(str).tolist()
    return f' (for example {_names(names, 3)})' if names else ''


def _states(data: pd.DataFrame, columns: Mapping[str, Optional[str]]) -> Optional[Finding]:
    state = data[columns['state']]
    bad = state.isna() | ~state.map(_is_text) | state.astype(str).str.strip().eq('')
    n = int(bad.sum())
    if n == 0:
        return None
    return Finding(
        'blank_state',
        f"{n:,} settlement{'s' if n != 1 else ''}{_settlement_examples(data, bad, columns)} "
        f"{'have' if n != 1 else 'has'} no state in '{columns['state']}' (blank, or not a state name), so "
        'they cannot be placed in a chart. Fill in the state and try again.',
        True, {'column': columns['state'], 'rows': n, 'total': len(data)})


def _coverage(data: pd.DataFrame, coverage_col: str, known: list[str]) -> list[Finding]:
    values = data[coverage_col].dropna()
    if values.empty:
        return [Finding(
            'no_coverage_values',
            f"The coverage column '{coverage_col}' is empty, so there is nothing to chart.", True,
            {'column': coverage_col})]
    if not values.map(_is_text).all():
        return [Finding(
            'coverage_not_text',
            f"The coverage column '{coverage_col}' holds numbers (or numbers mixed with text). It must hold the "
            f"coverage categories: {', '.join(known)}.", True, {'column': coverage_col})]
    found = sorted(values.astype(str).unique())
    matched = [v for v in found if v in known]
    unmatched = [v for v in found if v not in known]
    lower = {k.lower(): k for k in known}
    wrong_case = {v: lower[v.strip().lower()] for v in unmatched if v.strip().lower() in lower}
    hint = (' Spelled differently: ' + ', '.join(f"'{v}' should be '{k}'" for v, k in wrong_case.items()) + '.'
            if wrong_case else '')
    if not matched:
        return [Finding(
            'no_coverage_categories',
            f"None of the values in the coverage column '{coverage_col}' ({_names(found, 4)}) is a coverage "
            f"category, so there is nothing to chart. The categories are {', '.join(known)}.{hint}",
            True, {'column': coverage_col, 'found': found[:20], 'expected': known})]
    if not unmatched:
        return []
    left_out = int(values.astype(str).isin(unmatched).sum())
    return [Finding(
        'unknown_coverage_values',
        f"{left_out:,} settlement{'s' if left_out != 1 else ''} in '{coverage_col}' "
        f"{'have' if left_out != 1 else 'has'} a value that is not a coverage category ({_names(unmatched, 4)}), "
        f"so {'they are' if left_out != 1 else 'it is'} left out of the charts. The categories are "
        f"{', '.join(known)}.{hint}",
        False, {'column': coverage_col, 'values': unmatched[:20], 'rows': left_out})]


def _soft_findings(data: pd.DataFrame, campaign_day_col: str, columns: Mapping[str, Optional[str]]) -> list[Optional[Finding]]:
    findings: list[Optional[Finding]] = []
    if int(data[campaign_day_col].notna().sum()) == 0:
        findings.append(Finding(
            'no_rows_for_day',
            f"No settlement has a value in '{campaign_day_col}', so the daily charts will be empty (the "
            'cumulative charts are still made).', False, {'column': campaign_day_col}))
    lga = data[columns['lga']]
    blank_lga = lga.isna() | lga.astype(str).str.strip().eq('')
    n = int(blank_lga.sum())
    if n:
        findings.append(Finding(
            'blank_lga',
            f"{n:,} settlement{'s' if n != 1 else ''}{_settlement_examples(data, blank_lga, columns)} "
            f"{'have' if n != 1 else 'has'} no LGA, so {'they are' if n != 1 else 'it is'} left out of the LGA "
            'charts.', False, {'rows': n, 'total': len(data)}))
    return findings


def check_output(report: Report, reports: list) -> Report:
    """Add a warning when the finished report holds no charts at all. `reports` is the list the route returns."""
    if not reports:
        report.add(Finding('no_charts', 'The report has no charts, so the response is empty.', False, {}))
    report.log()
    return report
