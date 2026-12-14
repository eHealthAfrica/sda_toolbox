import logging

import pandas as pd
import geopandas as gpd

from toolbox.access.read import ReadDBData
from toolbox.utils import atimer
from toolbox.utils.offload import run_heavy
from toolbox.campaign.team_reviewer import (
    tracks_cleanup,
    match_vb_team_code,
    get_admin_names,
    create_unique_field,
    summarise_team_days,
    retrieve_admin_values,
    separate_code_imei,
    team_code_review,
    review_team_codes,
    placement_by_unique_code,
    TeamCodeBook,
)

def prepare_tracks_data(tracks: gpd.GeoDataFrame, vb_map: pd.DataFrame, admin_map: pd.DataFrame | None = None) -> gpd.GeoDataFrame:
    logging.info('Preparing tracks data for Analysis')
    tracks['track_date'] = tracks['timestamp'].dt.date
    valid_tracks = tracks_cleanup(tracks)
    if not vb_map.empty:
        valid_tracks = match_vb_team_code(vb_map, valid_tracks)

    enriched_tracks = get_admin_names(valid_tracks, admin_map)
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
    # The team code map is read once: it places the tracks (analytics) and is what the team codes are checked against.
    print('Analysing Tracks Team Codes...')
    admin_map = ReadDBData('team_code', False).read_data()
    active_tracks = prepare_tracks_data(tracks_data, vb_data, admin_map)
    team_analysis = process_tracks(active_tracks)
    # How the state/LGA/ward names were found (team code, location or both), carried through to the result.
    team_analysis['team_code_placement'] = team_analysis['unique_code'].map(placement_by_unique_code(active_tracks))
    daily_summary = parse_attributes(team_analysis)
    # Team codes are checked against the map code by code (state, LGA, ward), not against where the tracks were seen.
    reviewed = review_team_codes(daily_summary, campaign_code, TeamCodeBook.build(admin_map))
    daily_summary['team_code_flag'] = reviewed['team_code_flag']
    daily_summary['team_code_issue'] = reviewed['team_code_issue']

    return daily_summary


@atimer(display=True, title='GTS Device Team Review')
async def gts_device_team_analysis(tracks_data: gpd.GeoDataFrame, campaign_code: str, vb_data: pd.DataFrame) -> pd.DataFrame:
    # All the work is pandas/geopandas on the whole upload. Run on the event loop it would freeze every
    # other request (including /health) until it finished, so it goes to a worker thread (hardening H7).
    return await run_heavy(_analyse_device_teams, tracks_data, campaign_code, vb_data)


if __name__ == '__main__':
    import asyncio
    from toolbox.tracks_manager.tr import read_tracks

    tracks = asyncio.run(read_tracks(r"C:\Workspace\NEOC\NIPDs\NOV ROUND\Analysis\GIS\Tracks.gpkg"))
    res = asyncio.run(gts_device_team_analysis(tracks, 'NIPDs', pd.DataFrame()))
    res.to_csv(r'C:\Workspace\NEOC\NIPDs\NOV ROUND\Analysis\device_analysis_d2csv')
