import logging

import pandas as pd
import geopandas as gpd

from toolbox.models import State
from toolbox.access import DBWriter
from toolbox.campaign import CoverageDataSet
from toolbox.tracks_manager.preprocess import preprocess_tracks
from toolbox.campaign.ta_analysis import settlement_voronoi_visitation, gridded_settlement_visitation


def update_data(dataset: pd.DataFrame, table_name: str) -> None:
    if 'visitation_y' in dataset.columns:
        dataset.drop(columns='visitation_x', inplace=True, errors='ignore')
        dataset.rename(columns={'visitation_y': 'visitation'}, inplace=True)

    update_ids = dataset.loc[dataset['visitation']=='Visited', 'id'].values.tolist()
    DBWriter(table_name).save_data(update_ids)


def assess_grid_visitation(tracks: gpd.GeoDataFrame, state_info: State | list[State]) -> CoverageDataSet:
    logging.info('Finding Visited Settlement Grids and Generating Summary...')
    state_names: list[str] = [state_info.value] if isinstance(state_info, State) else [state.value for state in state_info]
    clipped_tracks = preprocess_tracks(tracks, state_info)
    updated_cumulative_summary, gridded_ta_col = gridded_settlement_visitation(clipped_tracks, state_names)
    tracks_count, ta_col = settlement_voronoi_visitation(clipped_tracks, state_names)
    updated_cumulative_summary = (
        updated_cumulative_summary.merge(tracks_count, left_on=gridded_ta_col, right_on=ta_col, how='left')
                                  .fillna(0)
                                  .set_index(gridded_ta_col)
    )

    return CoverageDataSet(gridded_ta_col, clipped_tracks, updated_cumulative_summary)
