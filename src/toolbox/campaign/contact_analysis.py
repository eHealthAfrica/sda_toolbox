from dataclasses import dataclass, field
from functools import cached_property
from collections import Counter
from typing import Optional
import logging
import re

import numpy as np
import pandas as pd
from tqdm import tqdm
from fuzzywuzzy import process

from toolbox.errors import DataContractError
from toolbox.exceptions import NoRecordsFound
from toolbox.utils import atimer
from toolbox.access import ReadDBData
from toolbox.utils.offload import run_heavy
from toolbox.matching.code_matching import fuzzy_match_codes
from toolbox.spatial_mgr import GeomColumns
from toolbox.tools import detect_settlement_id_field
from toolbox.mlos import detect_unique_admin_field, construct_new_unique, AdminColumns
from toolbox.mlos.validation.update.standardize import standardize_admin_records_to_boundary


def create_coord_id(dataset: pd.DataFrame, geom_cols: GeomColumns) -> pd.DataFrame:
    if geom_cols.not_found:
        dataset['coord_id'] = np.nan
        return dataset

    # A missing coordinate gives no id: as the string 'nan_nan' every coordinate-less settlement matched every other one
    # across rounds (thousands x thousands of rows, the MemoryError on large runs).
    dataset['coord_id'] = [
        np.nan if pd.isna(latitude) or pd.isna(longitude) else f"{latitude}_{longitude}"
        for latitude, longitude in zip(dataset[geom_cols.latitude], dataset[geom_cols.longitude])]

    return dataset


@dataclass
class IndicatorColumns:
    visitation: Optional[str] = None
    coverage: Optional[str] = None
    time_spent: Optional[str] = None

    @classmethod
    def create_from_data(cls, data: pd.DataFrame) -> "IndicatorColumns":
        visitation_col = cls._get_visitation_col(data)
        coverage_col = cls._get_coverage_col(data)
        # time_spent_col = cls._get_timespent_col(data)

        return IndicatorColumns(
            visitation=visitation_col,
            coverage=coverage_col,
            # time_spent=time_spent_col
        )

    @staticmethod
    def _get_visitation_col(df: pd.DataFrame):
        def review() -> str | None:
            cols_idx = {}
            cols = df.columns.tolist()
            for idx, col in enumerate(cols):
                if df[col].dtype.name !='str':
                    continue

                if pd.isna(df[col]).any():
                    continue

                col_values: list[str] = df[col].unique().tolist()
                if any([value.title() not in ['Visited', 'Not Yet Visited', 'Not Visited'] for value in col_values]):
                    continue

                cols_idx[col] = idx

            return max(cols_idx, key=cols_idx.get) if cols_idx else None

        return review()

    @staticmethod
    def _get_coverage_col(df: pd.DataFrame):
        coverage_options: list = process.extractBests('coverage', df.columns.to_list(), score_cutoff=95)
        if not coverage_options:
            return None

        options = dict(coverage_options)
        cols: list[str] = [col for col in options.keys()]
        for col in cols:
            col_type = df[col].dtype.name
            if col_type == 'str':
                return col

            if col_type in ['int', 'float']:
                from toolbox.campaign.campaign_tools import classify_coverage
                df[col] = df[col] if max(df[col] ) <=1 else df[col ] /100
                df[col] = df[col].apply(classify_coverage)
                return col

            return None

        return None

    @staticmethod
    def _get_timespent_col(df: pd.DataFrame):
        return None

    def indicators(self):
        key_col_map = self.__dict__
        return {
            key: col for key, col in key_col_map.items()
            if isinstance(col, str)
        }


@dataclass
class Dataset:
    round: str
    state: str
    dataset: pd.DataFrame
    geom_cols: GeomColumns
    indicators: IndicatorColumns
    _unique_code: str = field(init=False)

    def __post_init__(self):
        self.dataset = create_coord_id(self.dataset, self.geom_cols)

        unique_code = detect_unique_admin_field(self.dataset)
        if not unique_code:
            unique_code = 'unique_code'
            self.dataset = construct_new_unique(self.dataset, unique_code)

        if self.round != 'baseline':
            indicators = self.indicators.indicators()
            renamer = {col_name: f"{self.round}_{col_name}" for _, col_name in indicators.items()}
            self.dataset.rename(columns=renamer, inplace=True)

        self._unique_code = unique_code
        return self.dataset

    @property
    def unique_code(self):
        return self._unique_code

    @cached_property
    def settlement_id(self):
        return detect_settlement_id_field(self.dataset)

    def cols_map(self):
        cols_map = {
            'coord_id': 'coord_id',
            'unique_code': self.unique_code,
            'settlement_id': self.settlement_id
        }

        if self.geom_cols.not_found:
            cols_map.pop('coord_id')

        if self.settlement_id is None:
            cols_map.pop('settlement_id')

        return cols_map


def evaluate_coverage(coverages: tuple) -> str | None:
    """The most common coverage across the rounds that found the settlement (ties: the earliest round wins)."""
    matched_values: list[str] = [value for value in coverages if value != 'Not Found' and not pd.isna(value)]
    if not matched_values:
        return None

    matched_counter = dict(Counter(matched_values))
    return max(matched_counter, key=matched_counter.get)


def evaluate_settlement_coverage(data: pd.DataFrame):
    cols_check: list = [re.match(r'^final_.+?_coverage', col, re.IGNORECASE) for col in data.columns]
    coverage_cols: list[str] = [col.group(0) for col in cols_check if col]
    # A plain loop over row tuples: the tie-break above depends on round order, which a vectorised mode() does not keep.
    data['coverage'] = [evaluate_coverage(row) for row in data[coverage_cols].itertuples(index=False, name=None)]

    data.drop(columns=coverage_cols, inplace=True)

    return data


def evaluate_settlement_contacts(data: pd.DataFrame):
    cols_check: list = [re.match(r'^final_.+?_visitation', col, re.IGNORECASE) for col in data.columns]
    visitation_cols: list[str] = [col.group(0) for col in cols_check if col]
    values = data[visitation_cols]
    contacts = values.eq('Visited').sum(axis=1)
    found = values.isin(['Visited', 'Not Visited']).sum(axis=1)
    data['contact'] = contacts
    # Python's round() (not numpy's) so the proportions are exactly what the per-row version produced.
    data['contact_proportion'] = [
        round(contact / total, 2) if total else 0 for contact, total in zip(contacts.tolist(), found.tolist())]

    remapper = {col: col.replace('final_', '').replace('_visitation', '') for col in visitation_cols}
    data.rename(columns=remapper, inplace=True)

    return data


BOUNDARY_COLUMNS = ['statename', 'lganame', 'wardname']


def _dataset_states(data: pd.DataFrame, admin: AdminColumns) -> list[str]:
    return [state for state in data[admin.state].unique().tolist() if isinstance(state, str)]


def read_ward_boundaries(datasets: list[pd.DataFrame]) -> pd.DataFrame:
    """The ward names of every state in the datasets, in one non-spatial read (only the name columns are fetched)."""
    states = sorted({state for data in datasets for state in _dataset_states(data, AdminColumns.create_by_search(data))})
    try:
        boundaries = ReadDBData('wards', True).read_data({'statename': states})
    except NoRecordsFound:
        # Nothing in the ward boundary layer has any of these state names, which is a problem with the names in the
        # uploads (a different spelling, a code instead of a name), not with the tool.
        raise DataContractError(
            code='states_not_found',
            message=f"None of the states in the files ({', '.join(states[:6])}) is in the ward boundary layer. "
                    'Check the state names are spelled as full state names (for example Akwa Ibom, not AKS).',
            details={'states': states})
    return boundaries[BOUNDARY_COLUMNS]


def create_dataset(data: pd.DataFrame, round_name: str, boundaries: pd.DataFrame | None = None) -> Dataset:
    geo_cols = GeomColumns.get_geom_cols(data, False)
    admin: AdminColumns = AdminColumns.create_by_search(data)
    if boundaries is None:
        boundaries = read_ward_boundaries([data])
    # Only this dataset's states, as when each round read its own boundary.
    boundary = boundaries.loc[boundaries['statename'].isin(_dataset_states(data, admin))]
    data = standardize_admin_records_to_boundary(data, admin, boundary)
    indicator_columns: IndicatorColumns | None = IndicatorColumns.create_from_data(data=data) if round_name != 'baseline' else None
    campaign_dict = {'round': round_name, 'dataset': data, 'geom_cols': geo_cols, 'state': 'Kebbi', 'indicators': indicator_columns}
    campaign_dataset: Dataset = Dataset(**campaign_dict)
    return campaign_dataset


def harmonize_visitation(data: pd.DataFrame, visitation_cols: list[str]) -> np.ndarray:
    """Per row: 'Not Found' when every column is blank, 'Visited' when any column says so, else 'Not Visited'."""
    values = data[visitation_cols]
    return np.select(
        [values.isna().all(axis=1), values.eq('Visited').any(axis=1)], ['Not Found', 'Visited'], 'Not Visited')


def harmonize_coverage(data: pd.DataFrame, coverage_cols: list[str]) -> np.ndarray:
    """Per row: 'Not Found' when every column is blank, else the best coverage any column reports, else 'No Coverage'."""
    values = data[coverage_cols]
    levels = ['Fully Covered', 'Partially Covered', 'Poorly Covered']
    return np.select(
        [values.isna().all(axis=1)] + [values.eq(level).any(axis=1) for level in levels],
        ['Not Found'] + levels, 'No Coverage')


def evaluate_contact(baseline_data: Dataset, comparative_data: Dataset):
    baseline_map_cols: dict[str, str] = baseline_data.cols_map()
    comparative_map_cols: dict[str, str] = comparative_data.cols_map()
    df = baseline_data.dataset.copy()
    df.reset_index(drop=False, inplace=True, names='id')
    indicators_values_cols = []
    temp_cols = []
    for strategy, field_name in baseline_map_cols.items():
        if strategy not in comparative_map_cols:
            continue

        strategy_field = comparative_map_cols[strategy]
        indicators = list(comparative_data.indicators.indicators().values())
        indicator_mapping = {f"{comparative_data.round}_{ind}": f"{comparative_data.round}_{ind}_{strategy}" for ind in indicators}
        # Only the key and indicator columns, one row per key, blank keys removed. pandas joins NaN to NaN and pairs every
        # repeated key on one side with every one on the other, so the merge used to build up to millions of rows per
        # round before drop_duplicates below cut them back (the MemoryError). Keeping the first row per key gives the
        # same match that drop_duplicates(keep='first') kept.
        comp_table = (comparative_data.dataset[[strategy_field, *indicator_mapping]]
                      .rename(columns=indicator_mapping)
                      .dropna(subset=[strategy_field])
                      .drop_duplicates(subset=strategy_field, keep='first'))
        indicators_values_cols.extend(list(indicator_mapping.values()))

        if strategy == 'unique_code':
            # Fuzzy: join on the closest comparative code in the same ward rather than on an identical code.
            match_key = f'_{comparative_data.round}_matched_code'
            df[match_key] = df[field_name].map(fuzzy_match_codes(df[field_name], comp_table[strategy_field]))
            # Renamed so the merge can't clash with the baseline's own unique code column (both are often 'unique_code').
            comp_table = comp_table.rename(columns={strategy_field: match_key})
            columns = [match_key] + list(indicator_mapping.values())
            df = df.merge(comp_table[columns], how='left', on=match_key)
            temp_cols.append(match_key)
        else:
            columns = [strategy_field] + list(indicator_mapping.values())
            df = df.merge(comp_table[columns], how='left', right_on=strategy_field, left_on=field_name)

        df.drop_duplicates(subset='id', keep='first', inplace=True)

    logging.info("Harmonizing Triangulation")
    df[f'final_{comparative_data.round}_visitation'] = harmonize_visitation(df, indicators_values_cols)
    df[f'final_{comparative_data.round}_coverage'] = harmonize_coverage(df, indicators_values_cols)

    logging.info('Cleaning up Table and Removing Unnecessary Fields')
    drop_cols = indicators_values_cols + temp_cols + ['id'] + [col for col in list(comparative_map_cols.values()) if col not in list(baseline_map_cols.values())]
    df.drop(columns=drop_cols, inplace=True, errors='ignore')
    baseline_data.dataset = df
    return baseline_data


def _contact_analysis(baseline_settlements: pd.DataFrame, comparative_settlements: dict[str, pd.DataFrame]) -> pd.DataFrame:
    logging.info('Generating Datasets')
    # One boundary read for the whole run (it was one spatial read per round).
    boundaries = read_ward_boundaries([baseline_settlements, *comparative_settlements.values()])
    baseline_dataset = create_dataset(baseline_settlements, 'baseline', boundaries)
    previous_rounds_datasets = []

    for round_name, round_data in tqdm(comparative_settlements.items(), desc="Creating Datasets"):
        logging.info(f"Starting Triangulation Against {round_name} Data")
        round_dataset = create_dataset(round_data, round_name, boundaries)
        previous_rounds_datasets.append(round_dataset)
        baseline_dataset = evaluate_contact(baseline_dataset, round_dataset)

    processed_data = baseline_dataset.dataset.copy()
    logging.info('Calculating Contacts and Proportion of Visitation')
    processed_data = evaluate_settlement_contacts(processed_data)
    processed_data = evaluate_settlement_coverage(processed_data)
    processed_data.drop(columns=['coord_id'], inplace=True)
    return processed_data


@atimer(title='Contact Analysis', display=True)
async def execute_contact_analysis(baseline_settlements: pd.DataFrame, comparative_settlements: dict[str, pd.DataFrame]) -> pd.DataFrame:
    # Triangulating every previous campaign is minutes of pandas work: run it in a worker thread (hardening H7).
    return await run_heavy(_contact_analysis, baseline_settlements, comparative_settlements)


if __name__ == '__main__':
    import openpyxl
    import asyncio
    baseline_settlement_file = r"C:\Workspace\NEOC\MLOS\MLoS V13.1.xlsx"
    baseline_df = pd.read_excel(baseline_settlement_file)
    baseline_df = baseline_df[
        ['eha_guid', 'unique_code', 'state_name', 'lga_name', 'ward_name', 'settlement_name', 'latitude', 'longitude']]

    previous_camp_file = r"C:\Workspace\NEOC\CONTACT ANALYSIS\2026 Settlement Reach Compilation.xlsx"
    rounds = openpyxl.load_workbook(previous_camp_file).sheetnames
    campaign_datasets: dict[str, pd.DataFrame] = {}
    for camp_round in tqdm(rounds, total=len(rounds)):
        df = pd.read_excel(previous_camp_file, sheet_name=camp_round)
        campaign_datasets[camp_round] = df

    res = asyncio.run(execute_contact_analysis(baseline_df, campaign_datasets))
    res.to_csv(r'C:\Workspace\NEOC\CONTACT ANALYSIS\2026 Contact Analysis.csv', index=False)



