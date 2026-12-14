"""Data checks for the MLoS update from LGA validation files (PATCH /mlos/validation).

The update combines the validation workbooks/CSVs, standardizes them against the ward boundaries of their state, then
copies the validated values over the matching MLoS records. What the files can contain that stops it, or quietly
spoils the result:

  * the MLoS must have state, LGA, ward and settlement columns and latitude/longitude columns, and the validation
    files the same admin columns plus a `population` column (the target is derived from it) and either a settlement
    category column or urban/rural/scattered columns. A missing one stops the run with a bare error;
  * the validation files must be for one state: standardizing takes the ward boundaries of that one state;
  * records are matched on a unique code. When both files have one but no code is shared, nothing is updated; when
    few are shared, most of the MLoS is left as it was;
  * the same code twice in the validation files multiplies the MLoS records it matches, so the result has more rows
    than the MLoS it updates. The same code twice in the MLoS does the same.

Only what would stop the run is refused; every other finding is a warning. LOW_MATCH_SHARE is a first guess. The
column lookups are the tool's own (get_admin_col, GeomColumns, detect_unique_admin_field, find_column), imported
lazily so this module can be tested without the spatial libraries; tests pass finders instead.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping, Optional

import pandas as pd

from toolbox.dataops import thresholds
from toolbox.dataops.checks import Finding, Report, require_non_empty, row_count_ratio

TOOL = 'mlos_update'
ADMIN_FIELDS = ('state', 'lga', 'ward', 'settlement')
_FIELD_NAMES = {'state': 'state', 'lga': 'LGA', 'ward': 'ward', 'settlement': 'settlement name'}
LOW_MATCH_SHARE = thresholds.get('mlos_update.low_match_share')
NAMES_SHOWN = 6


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
    return GeomColumns.get_geom_cols(data, True)


def _default_unique_finder(data: pd.DataFrame) -> Optional[str]:
    from toolbox.mlos import detect_unique_admin_field
    try:
        return detect_unique_admin_field(data)
    except Exception:
        return None


def _default_column_finder(data: pd.DataFrame, name: str) -> Optional[str]:
    from toolbox.tools import find_column
    try:
        return find_column(data, name, error='ignore')
    except Exception:
        return None


def validate_input(
    mlos: pd.DataFrame,
    validation: pd.DataFrame,
    *,
    find_admin_cols: Optional[Callable[[pd.DataFrame], Mapping[str, Optional[str]]]] = None,
    find_geom_cols: Optional[Callable[[pd.DataFrame], Any]] = None,
    find_unique: Optional[Callable[[pd.DataFrame], Optional[str]]] = None,
    find_column: Optional[Callable[[pd.DataFrame, str], Optional[str]]] = None,
) -> Report:
    """Check the MLoS and the combined validation data. Raises DataContractError for what would stop the update;
    returns a Report holding the warnings otherwise."""
    find_admin_cols = find_admin_cols or _default_admin_finder
    find_geom_cols = find_geom_cols or _default_geom_finder
    find_unique = find_unique or _default_unique_finder
    find_column = find_column or _default_column_finder
    report = Report(TOOL)

    for data, label, code in ((mlos, 'The MLoS file', 'empty_mlos'),
                              (validation, 'The validation files', 'empty_validation')):
        empty = require_non_empty(data, label, code=code,
                                  message=f'{label} have no rows, so there is nothing to update from.'
                                  if data is validation else 'The MLoS file has no rows, so there is nothing to update.')
        report.add(empty)
        if empty is not None:
            return report.raise_if_fatal()

    columns = {}
    for data, label in ((mlos, 'MLoS'), (validation, 'validation')):
        try:
            found = dict(find_admin_cols(data) or {})
        except Exception:
            found = {}
        columns[label] = {f: found.get(f) for f in ADMIN_FIELDS}
        missing = [f for f in ADMIN_FIELDS if columns[label][f] not in data.columns]
        if missing:
            report.add(Finding(
                f'missing_admin_columns_{label.lower()}',
                f"The {label} data has no usable {', '.join(_FIELD_NAMES[f] for f in missing)} "
                f"column{'s' if len(missing) > 1 else ''}. The update needs state, LGA, ward and settlement names.",
                True, {'missing': missing, 'columns_found': [str(c) for c in list(data.columns)[:40]]}))

    try:
        geom = find_geom_cols(mlos)
    except ImportError:
        geom = None
    except Exception:
        geom = None
    if getattr(geom, 'latitude', None) not in mlos.columns or getattr(geom, 'longitude', None) not in mlos.columns:
        report.add(Finding(
            'no_coordinate_columns',
            'The MLoS file has no usable numeric latitude and longitude columns. A single text value in a '
            'coordinate column stops it being read as coordinates.', True, {}))

    if find_column(validation, 'population') not in validation.columns and 'population' not in validation.columns:
        report.add(Finding(
            'no_population_column',
            "The validation files have no 'population' column. The target population is calculated from it.",
            True, {}))
    category = find_column(validation, 'settlement_category')
    if category not in validation.columns:
        missing = [n for n in ('urban', 'rural', 'scattered') if find_column(validation, n) not in validation.columns]
        if missing:
            report.add(Finding(
                'no_settlement_category',
                'The validation files have neither a settlement category column nor urban, rural and scattered '
                f"columns (missing: {', '.join(missing)}).", True, {'missing': missing}))
    report.raise_if_fatal()

    state_col = columns['validation']['state']
    states = sorted({str(v).strip().title() for v in validation[state_col].dropna().unique()})
    if len(states) != 1:
        report.add(Finding(
            'validation_states',
            ('The validation files hold no state names.' if not states else
             f"The validation files hold {len(states)} states ({', '.join(states[:NAMES_SHOWN])}). The update "
             'standardizes them against the ward boundaries of one state: update one state at a time.'),
            True, {'states': states[:20]}))
        return report.raise_if_fatal()
    mlos_states = {str(v).strip().title() for v in mlos[columns['MLoS']['state']].dropna().unique()}
    if mlos_states and states[0] not in mlos_states:
        report.add(Finding(
            'state_not_in_mlos',
            f"The validation files are for {states[0]}, which is not a state in the MLoS "
            f"({', '.join(sorted(mlos_states)[:NAMES_SHOWN])}), so nothing in the MLoS will match.", False,
            {'validation_state': states[0], 'mlos_states': sorted(mlos_states)[:20]}))

    m_code, v_code = find_unique(mlos), find_unique(validation)
    if m_code in mlos.columns and v_code in validation.columns:
        shared = set(mlos[m_code].dropna().astype(str)) & set(validation[v_code].dropna().astype(str))
        share = len(shared) / max(mlos[m_code].nunique(), 1)
        if not shared:
            report.add(Finding(
                'no_matching_codes',
                f"No code in the MLoS column '{m_code}' appears in the validation column '{v_code}', so no record "
                'will be updated. Check both files use the same unique code.', False,
                {'mlos_column': m_code, 'validation_column': v_code}))
        elif share < LOW_MATCH_SHARE:
            report.add(Finding(
                'few_matching_codes',
                f"Only {len(shared):,} of the MLoS's {mlos[m_code].nunique():,} codes ({share * 100:.0f}%) appear in "
                'the validation files, so most of the MLoS will be left as it was.', False,
                {'matched': len(shared), 'share': round(share, 4)}))
        for data, code_col, label in ((mlos, m_code, 'MLoS'), (validation, v_code, 'validation files')):
            dup = int(data[code_col].dropna().duplicated().sum())
            if dup:
                report.add(Finding(
                    f'duplicate_codes_{label.split()[0].lower()}',
                    f"{dup:,} record(s) in the {label} repeat a code in '{code_col}'. Each repeat multiplies the "
                    'MLoS records it matches, so the updated file will have more rows than the MLoS.', False,
                    {'duplicates': dup, 'column': code_col}))
    return report.raise_if_fatal()


def check_output(report: Report, result: pd.DataFrame, rows_in: int) -> Report:
    """Add warnings about the updated MLoS. `rows_in` is the number of MLoS records."""
    report.add(row_count_ratio(len(result), rows_in, 'The updated MLoS', 'the MLoS file',
                               min_ratio=1.0, max_ratio=1.0))
    report.log()
    return report
