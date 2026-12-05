import logging

import pandas as pd
import geopandas as gpd

from toolbox.utils import atimer
from toolbox.utils.offload import run_heavy
from toolbox.campaign.team_reviewer import (
    tracks_cleanup,
    match_vb_team_code,
    build_tracks_admin_code,
    get_admin_names,
    create_unique_field,
    summarise_team_days,
    retrieve_admin_values,
    separate_code_imei,
    team_code_review,
)

def prepare_tracks_data(tracks: gpd.GeoDataFrame, vb_map: pd.DataFrame) -> gpd.GeoDataFrame:
    logging.info('Preparing tracks data for Analysis')
    tracks['track_date'] = tracks['timestamp'].dt.date
    valid_tracks = tracks_cleanup(tracks)
    if not vb_map.empty:
        valid_tracks = match_vb_team_code(vb_map, valid_tracks)

    # Team codes repeat on every track point, so build each distinct one's admin code once.
    admin_codes = {code: build_tracks_admin_code(code) for code in valid_tracks['Team Code'].unique()}
    valid_tracks['admincode'] = [admin_codes.get(code) for code in valid_tracks['Team Code'].tolist()]  # NaN: None
    enriched_tracks = get_admin_names(valid_tracks)
    enriched_tracks: gpd.GeoDataFrame = create_unique_field(enriched_tracks)
    return enriched_tracks


def process_tracks(field_tracks: gpd.GeoDataFrame):
    logging.info('Executing Device/team Analysis')
    # All team-days at once, on whole arrays (see summarise_team_days). It replaced a thread per group, which
    # gained nothing over one thread (the work held the GIL) and re-projected every group separately.
    return summarise_team_days(field_tracks)


def parse_attributes(summary: pd.DataFrame) -> pd.DataFrame:
    logging.info('Parsing Device/team Attributes')
    team_daily_summary = summary.copy()
    team_daily_summary = retrieve_admin_values(team_daily_summary)
    team_daily_summary = separate_code_imei(team_daily_summary)
    return team_daily_summary


def _analyse_device_teams(tracks_data: gpd.GeoDataFrame, campaign_code: str, vb_data: pd.DataFrame) -> pd.DataFrame:
    active_tracks = prepare_tracks_data(tracks_data, vb_data)
    team_analysis = process_tracks(active_tracks)
    daily_summary = parse_attributes(team_analysis)
    daily_summary['team_code_flag'] = daily_summary.apply(team_code_review, args=(campaign_code,), axis=1)

    return daily_summary


@atimer(display=True, title='GTS Device Team Review')
async def gts_device_team_analysis(tracks_data: gpd.GeoDataFrame, campaign_code: str, vb_data: pd.DataFrame) -> pd.DataFrame:
    # All the work is pandas/geopandas on the whole upload. Run on the event loop it would freeze every
    # other request (including /health) until it finished, so it goes to a worker thread (hardening H7).
    return await run_heavy(_analyse_device_teams, tracks_data, campaign_code, vb_data)


if __name__ == '__main__':
    import asyncio
    from toolbox.tracks_manager.tr import read_tracks

    tracks = asyncio.run(read_tracks(r"C:\Users\enyinnaya.nwaiwu\Downloads\export_1253_2026-11-08_14-39-37_combined.gpkg"))
    res = asyncio.run(gts_device_team_analysis(tracks, 'NIPDs', pd.DataFrame()))
    res.to_csv(r'C:\Workspace\NEOC\NIPDs\NOV ROUND\Analysis\device_analysis_d2csv')
