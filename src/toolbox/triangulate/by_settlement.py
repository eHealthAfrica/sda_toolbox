import concurrent.futures as cf
from functools import partial

import geopandas as gpd
from tqdm import tqdm
import pandas as pd

from toolbox import CPU_COUNT
from toolbox.models import State
from toolbox.configs import CONFIG
from toolbox.access import ReadDBData
from toolbox.mlos.mtools import concat_columns
from toolbox.triangulate.ttools import set_reach
from toolbox.matching.code_matching import fuzzy_match_codes, FUZZY_CODE_THRESHOLD
from toolbox.mlos import get_admin_col, AdminColumns, construct_new_unique
from toolbox.mlos.validation.update.standardize import standardize_admin_records_to_boundary, standardize_admin
from toolbox.mlos.transformers.common import standardize_value, update_abbreviations


def _get_ward_boundary(states: list[str]):
    ward_boundary_data = ReadDBData(
        CONFIG['DATASETS']['ward_boundary'], True).read_data({'statename': [states]})

    return ward_boundary_data[['statename', 'lganame', 'wardname']]



def cleanup_submission_admin_records(
        submission_datasets: dict[str, pd.DataFrame], unique_code: str, states: list[State])-> dict[str, pd.DataFrame]:

    usable_datasets = []
    ward_boundary_data = _get_ward_boundary([state.value for state in states])

    submission_datasets = tuple(submission_datasets.items())
    with cf.ProcessPoolExecutor(max_workers=CPU_COUNT) as executor:
        partial_cleaner = partial(
            clean_state_dataset, unique_code=unique_code, boundary=ward_boundary_data, states=states)
        results = executor.map(partial_cleaner, submission_datasets)

        for result in tqdm(results, total=len(submission_datasets), desc="Standardizing"):
            if result is None:
                continue

            usable_datasets.append(result)

    usable_datasets = {source: data for source, data in usable_datasets}
    print("Done Standardizing")
    return usable_datasets


def clean_state_dataset(
        submission_dataset: tuple[str, pd.DataFrame], unique_code: str,
        boundary: gpd.GeoDataFrame, states: list[State] | State) -> None | tuple[str, pd.DataFrame]:

    states = states if isinstance(states, list) else [states]
    source, dataset = submission_dataset
    admin = AdminColumns.create_by_search(dataset)

    state_datasets_ls = []
    for state in states:
        state_dataset = dataset.loc[dataset[admin.state].str.lower()==state.value.lower()]
        state_boundary = boundary.loc[boundary['statename'].str.lower()==state.value.lower()]
        if state_dataset.empty or state_boundary.empty:
            continue

        state_dataset = standardize_admin_records_to_boundary(state_dataset, admin, state_boundary)

        state_dataset[admin.settlement] = state_dataset[admin.settlement].apply(standardize_value)
        state_dataset[admin.settlement] = state_dataset.apply(update_abbreviations, args=(admin.settlement,), axis=1)
        state_dataset[unique_code] = state_dataset.apply(concat_columns, args=(admin,), axis=1)

        state_dataset.dropna(subset=[unique_code], inplace=True)
        state_dataset.drop_duplicates(subset=unique_code, inplace=True)
        state_datasets_ls.append(state_dataset)

    state_dataset = pd.concat(state_datasets_ls, ignore_index=True)
    return source, state_dataset


def _clean_settlement_list(base_settlement: pd.DataFrame, unique_col) -> tuple[pd.DataFrame, str]:
    set_admin = AdminColumns.create_by_search(base_settlement)
    states = base_settlement[set_admin.state].unique().tolist()
    states = [state.title() for state in states]
    ward_boundary = _get_ward_boundary(states)
    std_settlement = standardize_admin_records_to_boundary(base_settlement, set_admin, ward_boundary)

    std_settlement[f'{set_admin.settlement}_2'] = std_settlement.apply(
        update_abbreviations, args=(set_admin.settlement,), axis=1)

    settlement_list = construct_new_unique(std_settlement, unique_col, f'{set_admin.settlement}_2')
    return settlement_list, set_admin.settlement


def triangulate_by_settlement(
        settlement_list: pd.DataFrame, unique_col: str, submission_datasets: dict[str, pd.DataFrame], aoi: list[State])-> pd.DataFrame:
    """ Triangulate Settlement visitation by matching unique settlement codes from submission datasets """

    settlement_list, settlement_col = _clean_settlement_list(settlement_list, unique_col)
    usable_datasets = cleanup_submission_admin_records(submission_datasets, unique_col, aoi)
    match_key = f'{unique_col}_fuzzy_match'
    for source_name, dataset in tqdm(usable_datasets.items(), desc="By Settlement", total=len(usable_datasets)):
        dataset.reset_index(drop=False, inplace=True)
        settlement_list[match_key] = settlement_list[unique_col].map(
            fuzzy_match_codes(settlement_list[unique_col], dataset[unique_col], threshold=FUZZY_CODE_THRESHOLD))

        settlement_list = settlement_list.merge(
            dataset[[unique_col, 'index']].dropna(subset=[unique_col])
            .drop_duplicates(subset=unique_col).rename(columns={unique_col: match_key}),
            how='left', on=match_key, validate='m:1'
        )

        settlement_list.drop_duplicates(subset=unique_col, keep='first', inplace=True)
        settlement_list = set_reach(settlement_list, 'index', source_name)
        settlement_list.drop(columns=['index', match_key], inplace=True)

    settlement_list.drop(columns=f'{settlement_col}_2', inplace=True)
    settlement_list = construct_new_unique(settlement_list, unique_col, settlement_col)
    return settlement_list