"""Data checks for Disaggregate (POST /compiler/disaggregate).

Disaggregate splits one MLoS into a workbook with one sheet per state, LGA or ward. What can go wrong with it,
or be lost without anyone noticing:

  * it needs the state, LGA and ward columns, found by name. A file without them stops with a bare
    "ward could not be detected";
  * the sheet's group name is built by joining the state, LGA and ward names with "_". A name column that
    holds numbers (or a mixture of numbers and text) cannot be joined and stops the run;
  * a settlement with a blank state, LGA or ward name belongs to no group, so it is left out of the workbook
    without a word;
  * Excel cuts a sheet name to 31 characters, so two long ward names that start the same way get the SAME
    sheet name, and the second group's rows are written over the first's;
  * sheet names may not contain  [ ] : * ? / \\  and may not be empty, or the workbook cannot be written
    (`sheet_name` below replaces them, so a name that used to stop the run now just gets a dash);
  * a workbook with hundreds of sheets (a ward-level split of a whole country) is slow to write and to open.

What stops a run is only what would have crashed it anyway, now with a message that says what to fix. Every
other finding is a warning, so it can never block someone's run. The sheet count (MANY_SHEETS) is a first
guess for the tool owners to confirm.

The column lookup is the tool's own (get_admin_col), imported lazily so this module can be tested without the
spatial libraries; tests pass `find_admin_cols` instead.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Callable, Mapping, Optional

import pandas as pd

from toolbox.dataops import thresholds
from toolbox.dataops.checks import Finding, Report, require_non_empty

TOOL = 'disaggregate'

# Sheets in the workbook above which writing (and opening it) is likely to be slow.
MANY_SHEETS = thresholds.get('disaggregate.many_sheets')
# Excel's limit on the length of a sheet name.
SHEET_NAME_MAX = 31
EXAMPLES_SHOWN = 3

ADMIN_FIELDS = ('state', 'lga', 'ward')
_FIELD_NAMES = {'state': 'state', 'lga': 'LGA', 'ward': 'ward'}
_PLURALS = {'state': 'states', 'lga': 'LGAs', 'ward': 'wards'}
# The name columns each level's group is built from (the group name is their names joined with "_").
LEVEL_FIELDS = {'state': ('state',), 'lga': ('state', 'lga'), 'ward': ('state', 'lga', 'ward')}

_NOT_ALLOWED_IN_A_SHEET_NAME = re.compile(r'[\[\]:*?/\\]')
UNNAMED_SHEET = 'Unnamed'


def sheet_name(group: Any) -> str:
    """The name of the worksheet that holds the settlements of one group ("Kano_Dala_Ward 1" ->
    "Kano Dala Ward 1"). The one place sheet names are made, so the check below sees what the workbook gets."""
    text = ' '.join(_NOT_ALLOWED_IN_A_SHEET_NAME.sub('-', str(group)).split('_'))
    text = text[:SHEET_NAME_MAX].strip().strip("'").strip()      # Excel will not open a sheet named 'like this
    return text or UNNAMED_SHEET


def _default_admin_finder(data: pd.DataFrame) -> Mapping[str, Optional[str]]:
    from toolbox.mlos import get_admin_col
    return {field: get_admin_col(data, field, 'ignore') for field in ADMIN_FIELDS}


def _text_problems(series: pd.Series) -> int:
    """How many values of a name column could not be joined to other names: all of them for a column that is
    not text at all (numbers, or an empty one that reads back as float), else the non-blank values that are not
    text."""
    if not (pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series)):
        return len(series)
    values = series.dropna()
    return int((~values.map(lambda value: isinstance(value, str))).sum())


def validate_input(
    data: pd.DataFrame,
    level: str,
    *,
    find_admin_cols: Optional[Callable[[pd.DataFrame], Mapping[str, Optional[str]]]] = None,
) -> Report:
    """Check the MLoS before it is split. Raises DataContractError for what would crash the run; returns a
    Report holding the warnings otherwise."""
    find_admin_cols = find_admin_cols or _default_admin_finder
    report = Report(TOOL)

    empty = require_non_empty(data, 'The MLoS file', code='empty_mlos',
                              message='The MLoS file has no rows, so there is nothing to split.')
    report.add(empty)
    if empty is not None:
        return report.raise_if_fatal()

    try:
        found = find_admin_cols(data) or {}
    except Exception:
        found = {}
    columns = {field: found.get(field) for field in ADMIN_FIELDS}
    missing = [field for field in ADMIN_FIELDS if columns[field] not in data.columns]
    if missing:
        report.add(Finding(
            'missing_admin_columns',
            f"The MLoS file has no usable {', '.join(_FIELD_NAMES[f] for f in missing)} "
            f"column{'s' if len(missing) > 1 else ''}. The settlements are split by their state, LGA and ward "
            'names, so all three columns are needed.',
            True, {'missing': missing, 'columns_found': [str(c) for c in list(data.columns)[:40]]}))
        return report.raise_if_fatal()

    fields = LEVEL_FIELDS.get(str(level).lower(), LEVEL_FIELDS['ward'])
    wrong = {columns[f]: _text_problems(data[columns[f]]) for f in fields}
    wrong = {column: n for column, n in wrong.items() if n}
    if wrong:
        shown = ', '.join(f"'{column}' ({n:,} value{'s' if n != 1 else ''})" for column, n in wrong.items())
        report.add(Finding(
            'wrong_column_type',
            f'The names in {shown} are numbers, or a mixture of numbers and text, so they cannot be joined into '
            'sheet names. State, LGA and ward names must be text.',
            True, {'columns': wrong}))
    return report.raise_if_fatal()


def check_groups(report: Report, group_sizes: pd.Series, rows_in: int, level: str) -> Report:
    """Check the groups the settlements fell into, before the workbook is written. `group_sizes` has one entry
    per group: the group name as its index, the number of settlements in it as its value (what
    `data.groupby(...).size()` gives); `rows_in` is the number of settlements in the file. Raises
    DataContractError when no sheet could be written; otherwise adds warnings to `report`."""
    level = str(level).lower()
    groups = [str(name) for name in group_sizes.index]
    grouped = int(group_sizes.sum()) if len(group_sizes) else 0

    if not groups:
        report.add(Finding(
            'no_sheets',
            f'None of the {rows_in:,} settlements has the names needed to place it in a {level}, so the workbook '
            'would have no sheets. Check the state, LGA and ward columns are filled in.',
            True, {'rows': rows_in}))
        return report.raise_if_fatal()

    left_out = rows_in - grouped
    if left_out > 0:
        names = [_FIELD_NAMES[f] for f in LEVEL_FIELDS.get(level, LEVEL_FIELDS['ward'])]
        needs = names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' or ' + names[-1]
        report.add(Finding(
            'rows_left_out',
            f'{left_out:,} of {rows_in:,} settlements have no {needs} name, so they belong to no {level} and are '
            'left out of the workbook. Fill in their names and run it again to include them.',
            False, {'left_out': left_out, 'rows': rows_in, 'level': level}))

    by_sheet: dict[str, list[str]] = defaultdict(list)
    for group in groups:
        by_sheet[sheet_name(group)].append(group)
    shared = {name: names for name, names in by_sheet.items() if len(names) > 1}
    if shared:
        example_name, example = next(iter(shared.items()))
        report.add(Finding(
            'shared_sheet_names',
            f'{sum(len(v) for v in shared.values()):,} {_PLURALS.get(level, level)} share {len(shared):,} sheet name'
            f"{'s' if len(shared) != 1 else ''}, because Excel cuts a sheet name to {SHEET_NAME_MAX} characters "
            f"(for example {', '.join(repr(n) for n in example[:EXAMPLES_SHOWN])} are all '{example_name}'). "
            'The settlements of those groups are written into the same sheet and can overwrite one another.',
            False, {'sheets': {name: names[:10] for name, names in list(shared.items())[:20]}, 'level': level}))

    if len(groups) > MANY_SHEETS:
        report.add(Finding(
            'very_many_sheets',
            f'The workbook will have {len(groups):,} sheets, one for each {level}. That can be slow to write and '
            'to open in Excel. Splitting at a higher level (LGA or state) makes a smaller workbook.',
            False, {'sheets': len(groups), 'level': level}))

    report.log()
    return report.raise_if_fatal()
