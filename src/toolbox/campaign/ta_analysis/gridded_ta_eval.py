import logging

import numpy as np
import pandas as pd
import geopandas as gpd

from toolbox.campaign.campaign_tools import update_visitation, reassess_visitation
from toolbox.configs import CONFIG
from toolbox.access import ReadDBData
from toolbox.mlos import construct_new_unique


def calculate_weights_totals(summary_data: pd.DataFrame) -> pd.DataFrame:
    logging.info('Calculating Totals and Weights')
    summary_data['Total'] = summary_data['Visited'] + summary_data['Not Yet Visited']
    summary_data['Total Weight'] = summary_data['Visited Weight'] + summary_data['Not Yet Visited Weight']

    return summary_data


def generate_ta_cumulative_summary(target_area: gpd.GeoDataFrame, unique_col: str) -> pd.DataFrame:
    """Generates the Visitation count summary from the Target Area Dataset using the Unique Column

    Args:
        target_area (gpd.GeoDataFrame): Gridded Target Area Dataset
        unique_col (str): Unique Admin Concatenated Column

    Returns:
        pd.DataFrame: DataFrame with the summary of Visited and Non-Visited Settlement grids
    """
    logging.info(f"Generating Summary of Visitation by {unique_col}")
    target_area.drop_duplicates(subset=['rowid', 'visitation'], inplace=True)
    cumm_summary = target_area.pivot_table(
        index=unique_col,
        columns='visitation',
        values='weight',
        aggfunc=['count', 'sum'],
        fill_value=0
    )

    cumm_summary.columns = [f"{col[1]}_{col[0]}" for col in cumm_summary.columns]
    cumm_std_summary = cumm_summary.reset_index()
    col_renamer = {col: col.replace('_count', '').replace('_sum', ' Weight') for col in cumm_std_summary.columns}
    cumm_std_summary.rename(columns=col_renamer, inplace=True)

    summary_weights = calculate_weights_totals(cumm_std_summary)

    logging.info("Calculating Total")
    summary_weights.fillna(0, inplace=True)
    summary_weights["Total"] = summary_weights['Not Yet Visited'] + summary_weights['Visited']

    return summary_weights


def calculate_coverage(summary_data: pd.DataFrame) -> pd.DataFrame:
    """Sets the Visitation Status and Calculates Coverage"""
    logging.info('Calculating Settlement Coverage')

    summary_data['Coverage'] = summary_data['Visited'] / summary_data['Total']
    summary_data['Weighted Coverage'] = (summary_data['Visited'] * summary_data['Visited Weight']) / (
                summary_data['Total'] * summary_data['Total Weight'])

    summary_data['Coverage'] = summary_data['Coverage'].fillna(0)
    summary_data['Weighted Coverage'] = summary_data['Weighted Coverage'].fillna(0)

    return summary_data


def set_visitation(coverage_summary: pd.DataFrame) -> pd.DataFrame:
    coverage_summary['visitation'] = np.where(
        coverage_summary['Weighted Coverage'] >0.0,
        'Visited',
        'Not Yet Visited'
    )

    return coverage_summary


def find_and_update_visited_grids(tracks: gpd.GeoDataFrame, target_area: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Identifies grid cells which intersect with tracks and updates the visitation status

    Args:
        tracks (gpd.GeoDataFrame): Tracks Data
        target_area (gpd.GeoDataFrame): Gridded TA Dataset

    Returns:
        gpd.GeoDataFrame: updated target area dataset
    """
    logging.info("Identifying Visited Grids")

    if 'rowid' not in target_area.columns:
        target_area['rowid'] = target_area.index + 1

    target_area_columns = target_area.columns.tolist() + ['index_tracks']
    if 'visitation' not in target_area_columns:
        target_area_columns += ['visitation']

    joined_2 = target_area.sjoin(tracks, how='left', predicate='intersects', rsuffix='tracks').reset_index()
    joined_2['cumm'] = np.where(
        pd.notna(joined_2['index_tracks']),
        'Visited',
        'Not Yet Visited'
    )

    joined_2['visitation'] = joined_2.apply(update_visitation, axis=1)
    updated_ta = joined_2.loc[:, target_area_columns]

    return updated_ta


def gridded_settlement_visitation(tracks: gpd.GeoDataFrame, states: list[str]):
    datasets: dict = CONFIG['DATASETS']
    gridded_ta_data = ReadDBData(datasets['gridded_settlement_extent'], True).read_data({'state_name': states})
    gridded_ta_col: str | None ='eha_guid' # detect_unique_admin_field(gridded_ta_data)
    if not gridded_ta_col:
        gridded_ta_col: str = 'eha_guid'
        gridded_ta_data = construct_new_unique(gridded_ta_data, gridded_ta_col)

    if "index_tracks" in gridded_ta_data.columns:
        gridded_ta_data.drop(columns='index_tracks', inplace=True, errors='ignore')

    gridded_target_area = find_and_update_visited_grids(tracks, gridded_ta_data)
    cumulative_summary = generate_ta_cumulative_summary(gridded_target_area, gridded_ta_col)
    updated_cumulative_summary = calculate_coverage(cumulative_summary)
    updated_cumulative_summary = set_visitation(updated_cumulative_summary)

    return updated_cumulative_summary, gridded_ta_col