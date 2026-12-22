"""The ward boundary side of the MLoS admin-name standardizer (POST /qc/standardize/admin).

Reads the ward names of the states in a master list and runs
toolbox.mlos.validation.update.standardize.standardize_admin_records_to_boundary on it.
"""
from __future__ import annotations

import logging
from typing import Optional

import pandas as pd

from toolbox.access import ReadDBData
from toolbox.errors import DataContractError
from toolbox.exceptions import NoRecordsFound
from toolbox.mlos import AdminColumns
from toolbox.mlos.validation.update.standardize import standardize_admin_records_to_boundary

BOUNDARY_COLUMNS = ['statename', 'lganame', 'wardname']


def dataset_states(data: pd.DataFrame, state_column: str) -> list[str]:
    """The distinct state names of the file as the standardizer will spell them (title case), blanks left out."""
    names = data[state_column].dropna().astype(str).str.strip()
    return sorted({name.title() for name in names if name})


def read_boundary(states: list[str]) -> pd.DataFrame:
    """The state, LGA and ward names of the boundary layer for these states (one non-spatial read)."""
    try:
        boundary = ReadDBData('wards', True).read_data({'statename': states})
    except NoRecordsFound:
        # Nothing in the ward boundary layer has any of these state names: a problem with the names in the upload (a
        # different spelling, a code instead of a name), not with the tool.
        raise DataContractError(
            code='states_not_found',
            message=f"None of the states in the file ({', '.join(states[:6])}) is in the ward boundary layer. "
                    'Check the state names are spelled in full (for example Akwa Ibom, not AKS).',
            details={'states': states})
    return boundary[BOUNDARY_COLUMNS]


def states_without_boundary(states: list[str], boundary: pd.DataFrame) -> list[str]:
    """The states of the file the boundary layer has no wards for."""
    found = {str(name).strip().title() for name in boundary['statename'].dropna().unique()}
    return [state for state in states if state not in found]


def standardize_admin_names(
        data: pd.DataFrame, columns: dict[str, Optional[str]], boundary: pd.DataFrame) -> pd.DataFrame:
    """A standardized copy of the file (the upload itself is left as it was, so its names can still be counted)."""
    logging.info('Standardizing MLoS admin names to the ward boundary')
    admin = AdminColumns(
        state=columns['state'], lga=columns['lga'], ward=columns['ward'], settlement=columns['settlement'])
    return standardize_admin_records_to_boundary(data.copy(), admin, boundary)


if __name__ == '__main__':
    # Try the standardizer on one state of a master list, outside the API:
    #   python -m toolbox.mlos.admin_boundary <mlos file> <state> [<output.csv>]
    # The columns are matched the way POST /qc/standardize/admin matches them. Reads the ward boundary from the
    # database in .env.
    import asyncio
    import sys

    from toolbox.access.read_mgr import read_dataset
    from toolbox.dataops.mlos_admin_standardize import find_admin_columns

    if len(sys.argv) not in (3, 4):
        sys.exit('usage: python -m toolbox.mlos.admin_boundary <mlos file> <state> [<output.csv>]')
    path, state = sys.argv[1], sys.argv[2]
    df = asyncio.run(read_dataset(path))
    columns = find_admin_columns(df)
    missing = [level for level in ('state', 'lga', 'ward') if not columns[level]]
    if missing:
        sys.exit(f"No {', '.join(missing)} column found in {path}")
    state_df = df.loc[df[columns['state']].astype(str).str.strip().str.lower() == state.strip().lower()]
    if state_df.empty:
        sys.exit(f'No rows for the state {state!r} in {path}')
    result = standardize_admin_names(state_df, columns, read_boundary([state.strip().title()]))
    if len(sys.argv) == 4:
        result.to_csv(sys.argv[3], index=False)
        print(f'{len(result):,} rows written to {sys.argv[3]}')
    else:
        print(result[[columns[level] for level in ('state', 'lga', 'ward')]].drop_duplicates().to_string(index=False))
