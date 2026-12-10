"""Data checks for the contact analysis (POST /contact_analysis).

The analysis takes a baseline settlement list and a workbook with one sheet per previous campaign (round). It
finds each baseline settlement in each round (by coordinates, by settlement id and, fuzzily, by its
"State_LGA_Ward_Settlement" code) and reports in how many rounds it was visited, and its most common coverage.
What can go wrong with it, or be wrong without anyone noticing:

  * every sheet, and the baseline, must have state, LGA, ward and settlement name columns. The route only checked
    the state column (with an assert, which answered "500 Internal Server Error"); a missing LGA, ward or
    settlement column stopped the run with a bare "Missing Field", without saying which sheet;
  * the four name columns are title-cased and joined, so a column that holds numbers (or is empty, which reads
    back as numbers) stops the run;
  * an empty sheet (a notes tab, or one left over) stops the run;
  * the visitation column of a round is only recognised if EVERY cell holds "Visited", "Not Yet Visited" or
    "Not Visited". One blank cell, or one other word, and the round is read as having no visitation column: it
    contributes nothing and every baseline settlement shows "Not Found" for it, without a word;
  * the same for coverage: with no recognised coverage column the round's visited settlements read "No Coverage";
  * a sheet named "baseline" is not given the prefix every other round gets, so its columns clash with the
    baseline's own;
  * a round about other states than the baseline finds nothing; a round that finds (almost) none of the baseline
    settlements in the states it covers usually means the settlement names are spelled differently;
  * the result should hold one row per baseline settlement.

What stops a run is only what would have crashed it anyway, now with a message that says what to fix. Every
other finding is a warning, so it can never block someone's run. LOW_MATCH_SHARE is a first guess for the tool
owners to confirm.

The column lookups are the tool's own (get_admin_col, GeomColumns, IndicatorColumns), imported lazily so this
module can be tested without the spatial libraries; tests pass `find_admin_cols`, `find_geom_cols`,
`find_visitation_col` and `find_coverage_col` instead.
"""
from __future__ import annotations

from typing import Any, Callable, Iterable, Mapping, Optional

import pandas as pd

from toolbox.dataops import thresholds
from toolbox.dataops.checks import Finding, Report, require_non_empty, row_count_ratio

TOOL = 'contact_analysis'

BASELINE = 'baseline'
ADMIN_FIELDS = ('state', 'lga', 'ward', 'settlement')
_FIELD_NAMES = {'state': 'state', 'lga': 'LGA', 'ward': 'ward', 'settlement': 'settlement name'}
VISITATION_VALUES = ('Visited', 'Not Yet Visited', 'Not Visited')
NOT_FOUND = 'Not Found'
# A round that finds fewer than this share of the baseline settlements in the states it covers is reported.
LOW_MATCH_SHARE = thresholds.get('contact_analysis.low_match_share')
NAMES_SHOWN = 6
VISITATION_FINDING = 'visitation_not_detected'


def _default_admin_finder(data: pd.DataFrame) -> Mapping[str, Optional[str]]:
    from toolbox.mlos import get_admin_col
    found: dict[str, Optional[str]] = {}
    for field in ADMIN_FIELDS:
        try:
            found[field] = get_admin_col(data, field, 'ignore')
        except Exception:
            found[field] = None
    return found


def _default_geom_finder(data: pd.DataFrame) -> Any:
    from toolbox.spatial_mgr import GeomColumns
    return GeomColumns.get_geom_cols(data, False)


def _default_visitation_finder(data: pd.DataFrame) -> Optional[str]:
    from toolbox.campaign.contact_analysis import IndicatorColumns
    return IndicatorColumns._get_visitation_col(data)


def _default_coverage_finder(data: pd.DataFrame) -> Optional[str]:
    from toolbox.campaign.contact_analysis import IndicatorColumns
    # A shallow copy: the tool's own lookup writes back to the frame it is given for a numeric coverage column.
    return IndicatorColumns._get_coverage_col(data.copy(deep=False))


def _names(items: Iterable[Any]) -> str:
    names = [str(item) for item in items]
    shown = ', '.join(names[:NAMES_SHOWN])
    return shown + (f' and {len(names) - NAMES_SHOWN} more' if len(names) > NAMES_SHOWN else '')


def _is_text(series: pd.Series) -> bool:
    return pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series)


def _state_names(series: pd.Series) -> set[str]:
    """The states a column names, as the tool standardises them (stripped, title case) so spellings compare."""
    return {value.strip().title() for value in series.dropna().tolist() if isinstance(value, str) and value.strip()}


def validate_input(
    baseline: pd.DataFrame,
    rounds: Mapping[str, pd.DataFrame],
    *,
    find_admin_cols: Optional[Callable[[pd.DataFrame], Mapping[str, Optional[str]]]] = None,
    find_geom_cols: Optional[Callable[[pd.DataFrame], Any]] = None,
    find_visitation_col: Optional[Callable[[pd.DataFrame], Optional[str]]] = None,
    find_coverage_col: Optional[Callable[[pd.DataFrame], Optional[str]]] = None,
) -> Report:
    """Check the baseline and every round before the analysis runs. Raises DataContractError, naming every
    sheet that is a problem, for what would crash the run; returns a Report holding the warnings otherwise."""
    find_admin_cols = find_admin_cols or _default_admin_finder
    find_geom_cols = find_geom_cols or _default_geom_finder
    find_visitation_col = find_visitation_col or _default_visitation_finder
    find_coverage_col = find_coverage_col or _default_coverage_finder
    report = Report(TOOL)

    empty = require_non_empty(baseline, 'The baseline settlement list', code='empty_baseline',
                              message='The baseline settlement list has no rows, so there is nothing to analyse.')
    report.add(empty)
    if empty is not None:
        return report.raise_if_fatal()

    if not rounds:
        report.add(Finding(
            'no_previous_campaigns',
            'The previous campaigns workbook has no sheets to compare the baseline against. Add one sheet per '
            'previous campaign, each with state, LGA, ward and settlement name columns and a visitation column.',
            True, {}))
        return report.raise_if_fatal()

    frames: dict[str, tuple[str, pd.DataFrame]] = {BASELINE: ('The baseline settlement list', baseline)}
    frames.update({name: (f"Sheet '{name}'", frame) for name, frame in rounds.items()})

    admin_columns: dict[str, Mapping[str, Optional[str]]] = {}
    for key, (label, frame) in frames.items():
        columns = _admin_problems(report, frame, label, find_admin_cols)
        if columns is not None:
            admin_columns[key] = columns
    report.raise_if_fatal()

    states = {key: _state_names(frame[admin_columns[key]['state']]) for key, (_, frame) in frames.items()}
    if not any(states.values()):
        report.add(Finding(
            'no_states',
            'No state name could be read from the state columns (they are blank), so the settlements cannot be '
            'matched to the ward boundaries.', True, {}))
        return report.raise_if_fatal()

    report.add(_reserved_names(rounds))
    report.add(_no_visitation(rounds, find_visitation_col))
    report.add(_no_coverage(rounds, find_coverage_col))
    report.add(_no_coordinates(frames, find_geom_cols))
    report.add(_no_state_overlap(states, rounds))
    return report.raise_if_fatal()


def _admin_problems(
    report: Report, frame: pd.DataFrame, label: str, find_admin_cols: Callable[[pd.DataFrame], Mapping[str, Optional[str]]],
) -> Optional[Mapping[str, Optional[str]]]:
    """Add a fatal finding to `report` for each thing `frame` is missing; return its admin columns, or None
    when it has problems."""
    if frame is None or len(frame.columns) == 0 or len(frame) == 0:
        report.add(Finding('empty_sheet', f'{label} is empty. Remove the sheet or fill it in.', True, {'label': label}))
        return None

    try:
        found = dict(find_admin_cols(frame) or {})
    except Exception:
        found = {}
    columns = {field: found.get(field) for field in ADMIN_FIELDS}
    missing = [field for field in ADMIN_FIELDS if columns[field] not in frame.columns]
    if missing:
        report.add(Finding(
            'missing_admin_columns',
            f"{label} has no usable {', '.join(_FIELD_NAMES[f] for f in missing)} "
            f"column{'s' if len(missing) > 1 else ''}. Every sheet needs state, LGA, ward and settlement name columns.",
            True, {'label': label, 'missing': missing, 'columns_found': [str(c) for c in list(frame.columns)[:40]]}))
        return None

    not_text = [columns[field] for field in ADMIN_FIELDS if not _is_text(frame[columns[field]])]
    if not_text:
        report.add(Finding(
            'wrong_column_type',
            f"In {label}, {', '.join(repr(c) for c in not_text)} should hold names but holds numbers or nothing at "
            'all. State, LGA, ward and settlement names must be text.',
            True, {'label': label, 'columns': not_text}))
        return None
    return columns


def _reserved_names(rounds: Mapping[str, Any]) -> Optional[Finding]:
    clashes = [name for name in rounds if str(name).strip().lower() == BASELINE]
    if not clashes:
        return None
    return Finding(
        'reserved_sheet_name',
        f"The previous campaigns workbook has a sheet named {', '.join(repr(n) for n in clashes)}. That name is "
        'used for the baseline itself, so the sheet\'s columns clash with the baseline\'s. Rename the sheet.',
        False, {'sheets': clashes})


def _visitation_problem(frame: pd.DataFrame) -> str:
    """Why no column of a sheet was recognised as visitation, for the one most likely to be it."""
    named = [c for c in frame.columns if 'visit' in str(c).lower()]
    for column in named:
        values = frame[column].dropna()
        others = sorted({str(v) for v in values.unique() if str(v).title() not in VISITATION_VALUES})
        if others:
            return f"'{column}' also holds {_names(repr(o) for o in others[:3])}"
        blanks = len(frame) - len(values)
        if blanks:
            return f"'{column}' has {blanks:,} blank cell{'s' if blanks != 1 else ''}"
        return f"'{column}' is not text"
    return 'it has no column of Visited / Not Yet Visited / Not Visited values'


def _no_visitation(rounds: Mapping[str, pd.DataFrame], find_visitation_col: Callable[[pd.DataFrame], Optional[str]]) -> Optional[Finding]:
    sheets: dict[str, str] = {}
    for name, frame in rounds.items():
        try:
            found = find_visitation_col(frame)
        except Exception:
            found = None
        if not found:
            sheets[str(name)] = _visitation_problem(frame)
    if not sheets:
        return None
    parts = '; '.join(f"'{name}' ({why})" for name, why in list(sheets.items())[:3])
    more = f' and {len(sheets) - 3} more' if len(sheets) > 3 else ''
    return Finding(
        VISITATION_FINDING,
        f'No visitation column was recognised in {parts}{more}, so {"that sheet adds" if len(sheets) == 1 else "those sheets add"} '
        'nothing and every settlement shows "Not Found" for it. Every cell of the column must be Visited, Not Yet '
        'Visited or Not Visited, with none blank.',
        False, {'sheets': sheets})


def _no_coverage(rounds: Mapping[str, pd.DataFrame], find_coverage_col: Callable[[pd.DataFrame], Optional[str]]) -> Optional[Finding]:
    sheets = []
    for name, frame in rounds.items():
        try:
            found = find_coverage_col(frame)
        except Exception:
            found = None
        if not found:
            sheets.append(str(name))
    if not sheets:
        return None
    return Finding(
        'coverage_not_detected',
        f'No text coverage column (Fully / Partially / Poorly Covered) was found in {_names(repr(s) for s in sheets)}, '
        'so coverage for those rounds reads "No Coverage" for visited settlements.',
        False, {'sheets': sheets})


def _no_coordinates(frames: Mapping[str, tuple[str, pd.DataFrame]], find_geom_cols: Callable[[pd.DataFrame], Any]) -> Optional[Finding]:
    without = []
    for key, (label, frame) in frames.items():
        try:
            found = find_geom_cols(frame)
        except ImportError:
            return None
        except Exception:
            found = None
        latitude, longitude = getattr(found, 'latitude', None), getattr(found, 'longitude', None)
        if latitude not in frame.columns or longitude not in frame.columns:
            without.append(label)
    if not without:
        return None
    return Finding(
        'no_coordinates',
        f'No latitude and longitude columns were found in {_names(without)}, so its settlements are matched by '
        'name only, which finds fewer matches.',
        False, {'sheets': without})


def _no_state_overlap(states: Mapping[str, set[str]], rounds: Mapping[str, Any]) -> Optional[Finding]:
    baseline_states = states[BASELINE]
    apart = [str(name) for name in rounds if states.get(name) and baseline_states and not (states[name] & baseline_states)]
    if not apart:
        return None
    return Finding(
        'no_state_overlap',
        f'{_names(repr(n) for n in apart)} covers none of the states in the baseline list, so no baseline settlement '
        'can be found in it. Check the state names.',
        False, {'sheets': apart})


def round_states(baseline: pd.DataFrame, rounds: Mapping[str, pd.DataFrame],
                 *, find_admin_cols: Optional[Callable[[pd.DataFrame], Mapping[str, Optional[str]]]] = None
                 ) -> tuple[Optional[str], dict[str, set[str]]]:
    """(the baseline's state column, the states each round covers), for check_output. Call it on the files as
    uploaded, before the analysis standardises the names in place."""
    find_admin_cols = find_admin_cols or _default_admin_finder
    state_column = (find_admin_cols(baseline) or {}).get('state')
    covered: dict[str, set[str]] = {}
    for name, frame in rounds.items():
        column = (find_admin_cols(frame) or {}).get('state')
        covered[str(name)] = _state_names(frame[column]) if column in frame.columns else set()
    return state_column, covered


def check_output(
    report: Report, result: pd.DataFrame, rows_in: int, round_names: Iterable[str],
    state_column: Optional[str] = None, covered_states: Optional[Mapping[str, set[str]]] = None,
) -> Report:
    """Add warnings about the finished analysis to `report`. `rows_in` is the number of baseline settlements;
    `round_names` are the sheet names, as they head the result's columns; `state_column` and `covered_states` are
    from round_states(), to judge each round only on the baseline settlements in the states it covers."""
    report.add(row_count_ratio(len(result), rows_in, 'The contact analysis', 'the baseline settlement list',
                               min_ratio=1.0, max_ratio=1.0))
    if rows_in <= 0 or len(result) == 0:
        report.log()
        return report

    already = {name for f in report.findings if f.code == VISITATION_FINDING for name in (f.details or {}).get('sheets', {})}
    result_states = None
    if state_column and state_column in result.columns and _is_text(result[state_column]):
        result_states = result[state_column].str.strip().str.title()

    silent, thin = [], []
    for name in round_names:
        name = str(name)
        if name in already or name not in result.columns:
            continue
        in_scope = pd.Series(True, index=result.index)
        scope = (covered_states or {}).get(name)
        if result_states is not None and scope:
            in_scope = result_states.isin(scope)
        scoped = int(in_scope.sum())
        if scoped == 0:
            continue    # no baseline settlement in the round's states: no_state_overlap said so
        found = int((result.loc[in_scope, name] != NOT_FOUND).sum())
        if found == 0:
            silent.append(name)
        elif found / scoped < LOW_MATCH_SHARE:
            thin.append((name, found, scoped))

    if silent:
        report.add(Finding(
            'round_no_matches',
            f'No baseline settlement was found in {_names(repr(n) for n in silent)}. Check that its settlement and '
            'ward names are spelled the way the baseline spells them.', False, {'rounds': silent}))
    if thin:
        parts = ', '.join(f"'{name}' ({found:,} of {scoped:,})" for name, found, scoped in thin[:3])
        report.add(Finding(
            'round_few_matches',
            f'Only a few baseline settlements were found in {parts}. If that is not expected, check the settlement '
            'names match the baseline\'s.', False,
            {'rounds': [{'round': n, 'found': f, 'baseline': s} for n, f, s in thin]}))
    report.log()
    return report
