"""Data checks for the MLoS standardizer (POST /qc/standardize).

The standardizer title-cases the MLoS, tidies the take-off point, fixes the preset columns, recalculates the
population columns and fills missing global ids. What the file can contain that stops it, or quietly leaves most of
it untouched:

  * a file with no rows or no columns has nothing to standardize;
  * two columns with the same header: the standardizer addresses columns by name, so it works on one of them and
    leaves the other as it was (or stops with a "truth value of a Series is ambiguous" error);
  * a file with no take-off point column: the take-off step looks the column up by name and stops with the unhelpful
    "None not found in MLoS data" (found by the canary, which fed it a settlement list);
  * a file in which none of the MLoS attribute columns (yes/no, numeric, preset) can be found. The run finishes and
    changes only capitalisation, which is rarely what was wanted: usually the headers are spelled differently;
  * the result must have the rows it was given, and each global id must be unique.

Only an empty file, one with a repeated header or one with no take-off point column stops a run; the rest are warnings
so they can never block it. The attribute finder is the tool's own (attr_builder.map_columns), imported lazily so
this module can be tested without the fuzzy matching libraries; tests pass `find_attribute_columns` and
`find_take_off_column` instead.
"""
from __future__ import annotations

from typing import Callable, Mapping, Optional

import pandas as pd

from toolbox.dataops.checks import Finding, Report, require_non_empty, row_count_ratio

TOOL = 'mlos_standardize'
NAMES_SHOWN = 6


def _default_attribute_finder(data: pd.DataFrame) -> Mapping[str, Mapping[str, str]]:
    from toolbox.mlos.attr_builder import map_columns
    return map_columns(list(data.columns))


def _default_take_off_finder(data: pd.DataFrame) -> Optional[str]:
    """The take-off point column, matched the way the tool matches it (a fuzzy match on 'take_off_point'), but without
    the tool's habit of adding an empty column when there is none. None when the file has none."""
    from fuzzywuzzy import process
    columns = [c for c in data.columns if isinstance(c, str)]
    found = process.extractBests('take_off_point', columns, score_cutoff=90, limit=1)
    return found[0][0] if found else None


def find_guid_column(data: pd.DataFrame) -> Optional[str]:
    """The MLoS global id column, or None when the file has none."""
    from toolbox.configs import CONFIG
    from toolbox.tools import find_column
    try:
        return find_column(data, CONFIG['ATTRIBUTE_COLUMNS']['GUID']['MLOS'], error='ignore')
    except Exception:
        return None


def validate_input(
    data: pd.DataFrame,
    *,
    find_attribute_columns: Optional[Callable[[pd.DataFrame], Mapping[str, Mapping[str, str]]]] = None,
    find_take_off_column: Optional[Callable[[pd.DataFrame], Optional[str]]] = None,
) -> Report:
    """Check the MLoS file the standardizer is about to run on. Raises DataContractError for what would stop it;
    returns a Report holding the warnings otherwise."""
    find_attribute_columns = find_attribute_columns or _default_attribute_finder
    find_take_off_column = find_take_off_column or _default_take_off_finder
    report = Report(TOOL)

    empty = require_non_empty(data, 'The MLoS file', code='empty_mlos',
                              message='The MLoS file has no rows, so there is nothing to standardize.')
    report.add(empty)
    if empty is not None:
        return report.raise_if_fatal()

    names = [str(c) for c in data.columns]
    repeated = sorted({n for n in names if names.count(n) > 1})
    if repeated:
        report.add(Finding(
            'repeated_headers',
            f"{', '.join(repr(n) for n in repeated[:NAMES_SHOWN])} appear{'s' if len(repeated) == 1 else ''} as the "
            'header of more than one column. The standardizer works on columns by name, so it cannot tell them apart. '
            'Rename or remove the repeated columns.', True, {'columns': repeated[:20]}))
        return report.raise_if_fatal()

    try:
        has_take_off_column = find_take_off_column(data) is not None
    except ImportError:
        has_take_off_column = True  # the matching library is not available here, so the column cannot be judged
    except Exception:
        has_take_off_column = True  # a failing lookup must not block a run the tool itself might manage
    if not has_take_off_column:
        report.add(Finding(
            'no_take_off_point_column',
            'The file has no take-off point column, which the standardizer needs (it tidies the take-off point names). '
            'Add a column called take_off_point, or check the header is spelled that way. If this is a settlement list '
            'and not an MLoS, it does not need standardizing.', True, {'columns_found': names[:40]}))
        return report.raise_if_fatal()

    try:
        found = find_attribute_columns(data) or {}
    except ImportError:
        found = None  # the matching libraries are not available here, so the columns cannot be judged
    except Exception:
        found = {}
    if found is not None and not any(found.values()):
        report.add(Finding(
            'no_attribute_columns',
            'None of the MLoS attribute columns (yes/no columns such as urban or rural, population and target '
            'columns, day of activity, accessibility status) could be found by name, so only capitalisation will be '
            'standardized. Check the column headers are spelled as in the MLoS template.',
            False, {'columns_found': names[:40]}))
    return report.raise_if_fatal()


def check_output(report: Report, result: pd.DataFrame, rows_in: int, *, guid_column: Optional[str] = None) -> Report:
    """Add warnings about the standardized table. `guid_column` is the global id column, when the file has one."""
    report.add(row_count_ratio(len(result), rows_in, 'The standardized MLoS', 'the MLoS file',
                               min_ratio=1.0, max_ratio=1.0))
    if guid_column and guid_column in result.columns:
        ids = result[guid_column].dropna()
        duplicated = int(ids.duplicated().sum())
        if duplicated:
            report.add(Finding(
                'duplicate_global_ids',
                f"{duplicated:,} record(s) share a global id with another record in '{guid_column}' after "
                'standardizing. Global ids should be unique: run the fixer with "set global id" to give the repeated '
                'ones new ids.', False, {'duplicated': duplicated, 'column': guid_column}))
    report.log()
    return report
