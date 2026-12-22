import logging
from typing import Any

import pandas as pd
from tqdm import tqdm
import geopandas as gpd
from fuzzywuzzy import process
from rapidfuzz import fuzz as rf_fuzz, process as rf_process, utils as rf_utils

from toolbox.configs import CONFIG
from toolbox.access import ReadDBData
from toolbox.models import State, Policy
from toolbox.exceptions import DataError
from toolbox.mlos import get_admin_col, AdminColumns


def get_team_code(source_team_code: Any):
    if pd.isna(source_team_code):
        return None

    team_code = str(source_team_code).split("/")[-1]
    return team_code


def compare_admin_data(row: pd.Series, admin_col: str, admin_names: list) -> str:
    admin_name = row[admin_col]
    match = process.extractBests(admin_name, admin_names, score_cutoff=80, limit=1)
    if not match:
        return admin_name

    return match[0][0]


def compare_admin_data_ii(record_admin:str, admin_names: list, cutoff: int=80) -> str:
    # rapidfuzz with fuzzywuzzy's defaults (WRatio on lower-cased, punctuation-stripped text): the same choice as
    # fuzzywuzzy's extractBests(limit=1), many times faster.
    match = rf_process.extractOne(
        query=record_admin, choices=admin_names, scorer=rf_fuzz.WRatio,
        processor=rf_utils.default_process, score_cutoff=cutoff
    )

    if not match:
        return record_admin

    return match[0]


def standardize_admin_records(dataset: pd.DataFrame, purpose: Policy):
    print('Data Cleanup and Standardization of Validation Dataset')
    admin_cols = {
        level: get_admin_col(dataset, level) for level # noqa
        in ['state', 'lga', 'ward', 'settlement']
    }

    admin: AdminColumns = AdminColumns(**admin_cols)
    dataset = dataset.loc[dataset[admin.state].notna()]

    states = dataset[admin.state].unique().tolist()
    if len(states) != 1:
        raise DataError('expected only one state',
                        f'state information on {", ".join(states)} found')

    state: State = State[states[0].title()]
    ward_data: pd.DataFrame = ReadDBData(
        CONFIG['DATASETS']['ward_boundary'], False).read_data({'statecode': state.state_code})

    # Todo: make a copy of ward_boundary data and create 2 concatenations State_LGA and State_LGA_Ward for better comparison
    ward_col = get_admin_col(ward_data, 'ward')
    wards = ward_data[ward_col].unique().tolist()
    tqdm.pandas(desc='checking ward names')
    #Todo: figure out how to filter and pass wards within the same LGA
    dataset[admin.ward] = dataset.progress_apply(compare_admin_data, args=(admin.ward, wards), axis=1)
    team_col = CONFIG['REMAPPERS'][purpose.value]['team_code']
    dataset[team_col] = dataset[team_col].apply(get_team_code)

    lga_col = get_admin_col(ward_data, 'lga')
    lgas = ward_data[lga_col].unique().tolist()
    tqdm.pandas(desc='checking lga names')
    dataset[admin.lga] = dataset.progress_apply(compare_admin_data, args=(admin.lga, lgas), axis=1)
    dataset.drop_duplicates(subset='unique_code', keep='first', inplace=True)

    return dataset


def _title_admin_name(value: Any) -> Any:
    """'KAFIN_ROMI' -> 'Kafin-Romi'. Anything that is not text (a blank, a numeric code) is kept as it is."""
    return value.title().replace('_', '-') if isinstance(value, str) else value


def standardize_admin(dataset: gpd.GeoDataFrame | pd.DataFrame, admin: AdminColumns | None) -> gpd.GeoDataFrame | pd.DataFrame:
    """Title-case the admin columns and turn underscores into hyphens, in place.

    A level the file has no column for (None, as the settlement often is) is skipped. Only text is changed: a
    numeric code or a blank stays as it was (`.str` would have raised on a numeric column and blanked the numbers in
    a mixed one)."""
    admin = admin if admin else AdminColumns.create_by_search(dataset)
    for admin_col in admin.__dict__.values():
        if admin_col is None:
            continue
        dataset[admin_col] = dataset[admin_col].map(_title_admin_name)

    return dataset


def standardize_admin_records_to_boundary(dataset: pd.DataFrame, admin: AdminColumns, boundary: pd.DataFrame) -> pd.DataFrame:
    logging.info('Standardize Admin Records')
    # Title case first: the names the boundary does not match (and the state, which is not matched) come out in the
    # same form as those it does.
    dataset = standardize_admin(dataset, admin)

    # 'State*LGA' and 'State*LGA*Ward' keys are built with zip + f-strings instead of row-wise apply: the same strings
    # (a blank still becomes 'nan'), without building a Series per row. The boundary is no longer modified.
    boundary_lgas = [f"{state}*{lga}" for state, lga in zip(boundary['statename'], boundary['lganame'])]
    boundary_wards = list(dict.fromkeys(f"{lga}*{ward}" for lga, ward in zip(boundary_lgas, boundary['wardname'])))
    boundary_lgas = list(dict.fromkeys(boundary_lgas))

    lga_keys = [f"{state}*{lga}" for state, lga in zip(dataset[admin.state], dataset[admin.lga])]
    lga_renamer = {lga: compare_admin_data_ii(lga, boundary_lgas) for lga in dict.fromkeys(lga_keys)}
    lga_keys = [lga_renamer[lga] for lga in lga_keys]
    dataset[admin.lga] = [lga.split('*')[-1] for lga in lga_keys]

    # Each ward is matched only against the wards of the LGA it was matched to above (a few dozen names, not the whole
    # state). A ward whose LGA was not found in the boundary is still matched against every ward.
    wards_by_lga: dict[str, list[str]] = {}
    for ward in boundary_wards:
        wards_by_lga.setdefault(ward.rsplit('*', 1)[0], []).append(ward)

    ward_keys = [f"{lga}*{ward}" for lga, ward in zip(lga_keys, dataset[admin.ward])]
    ward_renamer = {
        ward: compare_admin_data_ii(ward, wards_by_lga.get(ward.rsplit('*', 1)[0], boundary_wards), 90)
        for ward in dict.fromkeys(ward_keys)}

    dataset[admin.ward] = [ward_renamer[ward].split('*')[-1] for ward in ward_keys]

    return dataset