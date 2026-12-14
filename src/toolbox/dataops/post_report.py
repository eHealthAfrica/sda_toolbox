"""Data checks for the Post Implementation report (POST /reports/post), run before any chart is drawn.

The report draws, for every LGA, a pie chart of the settlement coverage and a bar chart per ward. It needs the same
things as the daily report, and what a settlement list can contain that stops it, or spoils it, is much the same:

  * the settlement list must have state, LGA, ward and settlement name columns. Without them the run stops with a
    bare "could not be detected";
  * the LGA and ward names are changed with string methods (and "/" is replaced), so a column that holds numbers,
    or nothing at all, stops the run;
  * every LGA chart is found again by splitting "State_LGA" on the underscore, so a state or LGA name that contains
    an underscore stops the run with "too many values to unpack";
  * the report column must hold the coverage categories (Fully Covered, Partially Covered, Poorly Covered, No
    Coverage). Values spelled another way are left out of the charts without a word; when none match, there is
    nothing to draw;
  * a settlement with no state or LGA is not refused: it is charted under a state or LGA called "Nan", and one with
    no ward is left out of the ward charts. Both are warned about.

What stops a run is only what would have crashed it anyway, now with a message that says what to fix. Every
other finding is a warning, so it can never block someone's run.

The column lookup is the tool's own (get_admin_col), imported lazily so this module can be tested without the
spatial libraries; tests pass `find_admin_cols` and `known_values` instead. The coverage-value checks are the
daily report's.
"""
from __future__ import annotations

from typing import Callable, Mapping, Optional

import pandas as pd

from toolbox.dataops import daily_report as daily
from toolbox.dataops.checks import Finding, Report, require_columns, require_non_empty

TOOL = 'post_implementation_report'

ADMIN_FIELDS = daily.ADMIN_FIELDS
_FIELD_NAMES = daily._FIELD_NAMES


def _blank(series: pd.Series) -> pd.Series:
    return series.isna() | series.astype(str).str.strip().eq('')


def _text_problem(series: pd.Series) -> bool:
    """True for a column that is not text at all (numbers, or empty, which reads back as float)."""
    return not (pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series))


def validate_input(
    data: pd.DataFrame,
    report_col: str,
    *,
    find_admin_cols: Optional[Callable[[pd.DataFrame], Mapping[str, Optional[str]]]] = None,
    known_values: Optional[list[str]] = None,
) -> Report:
    """Check the settlement list and the report (coverage) column. Raises DataContractError for what would stop the
    report; returns a Report holding the warnings otherwise."""
    find_admin_cols = find_admin_cols or daily._default_admin_finder
    report = Report(TOOL)

    empty = require_non_empty(data, 'The settlement list', code='empty_settlements',
                              message='The settlement list has no rows, so there is nothing to report on.')
    report.add(empty)
    if empty is not None:
        return report.raise_if_fatal()

    missing = require_columns(data, [report_col], 'The settlement list')
    if missing is not None:
        missing.message += ' Type the column name exactly as it is in the file.'
    report.add(missing)
    if missing is not None:
        return report.raise_if_fatal()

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
            f"column{'s' if len(lacking) > 1 else ''}. The charts are drawn per LGA and ward, so the file needs "
            'state, LGA, ward and settlement name columns.',
            True, {'missing': lacking, 'columns_found': [str(c) for c in list(data.columns)[:40]]}))
        return report.raise_if_fatal()

    not_text = [columns[f] for f in ('state', 'lga', 'ward') if _text_problem(data[columns[f]])]
    if not_text:
        report.add(Finding(
            'wrong_column_type',
            f"{', '.join(repr(c) for c in not_text)} should hold names but holds numbers or nothing at all. State, "
            'LGA and ward names must be text.', True, {'columns': not_text}))
        return report.raise_if_fatal()

    underscores = {}
    for field in ('state', 'lga'):
        names = data[columns[field]].dropna().astype(str)
        bad = sorted(set(names[names.str.contains('_', regex=False)]))
        if bad:
            underscores[columns[field]] = bad
    if underscores:
        shown = '; '.join(f"'{column}': {daily._names(names, 3)}" for column, names in underscores.items())
        report.add(Finding(
            'underscore_in_name',
            f'A state or LGA name contains an underscore ({shown}). The charts are matched back to their LGA by '
            'splitting "State_LGA" on the underscore, so it cannot be used in these names. Replace it (a hyphen or '
            'a space will do) and try again.', True, {'names': underscores}))

    report.add(*daily._coverage(
        data, report_col, known_values if known_values is not None else daily._default_known_values()))
    report.add(*_blank_names(data, columns))
    return report.raise_if_fatal()


def _blank_names(data: pd.DataFrame, columns: Mapping[str, Optional[str]]) -> list[Optional[Finding]]:
    findings: list[Optional[Finding]] = []
    for field, effect in (
            ('state', 'they are charted under a state called "Nan"'),
            ('lga', 'they are charted under an LGA called "Nan"'),
            ('ward', 'they are left out of the ward charts')):
        n = int(_blank(data[columns[field]]).sum())
        if n:
            findings.append(Finding(
                f'blank_{field}',
                f"{n:,} settlement{'s' if n != 1 else ''} {'have' if n != 1 else 'has'} no {_FIELD_NAMES[field]} in "
                f"'{columns[field]}', so {effect if n != 1 else effect.replace('they are', 'it is')}.",
                False, {'column': columns[field], 'rows': n, 'total': len(data)}))
    return findings


def check_output(report: Report, reports: list, lga_count: Optional[int] = None) -> Report:
    """Add warnings about the finished report. `reports` is the list the route returns; `lga_count` is the number
    of distinct LGAs in the settlement list, each of which should have a summary and a ward chart."""
    if not reports:
        report.add(Finding('no_charts', 'The report has no charts, so the response is empty.', False, {}))
    elif lga_count and len(reports) != 2 * lga_count:
        report.add(Finding(
            'charts_missing',
            f'The report has {len(reports):,} charts but {lga_count:,} LGAs should give {2 * lga_count:,} (a summary '
            'and a ward chart each).', False, {'charts': len(reports), 'lgas': lga_count}))
    report.log()
    return report


def count_lgas(data: pd.DataFrame, *, find_admin_cols: Optional[Callable[[pd.DataFrame], Mapping[str, Optional[str]]]] = None) -> int:
    """How many distinct State_LGA pairs the settlement list holds (the report draws two charts for each)."""
    find_admin_cols = find_admin_cols or daily._default_admin_finder
    found = find_admin_cols(data) or {}
    state, lga = found.get('state'), found.get('lga')
    if state not in data.columns or lga not in data.columns:
        return 0
    return len({(str(s), str(l)) for s, l in zip(data[state].tolist(), data[lga].tolist())})
