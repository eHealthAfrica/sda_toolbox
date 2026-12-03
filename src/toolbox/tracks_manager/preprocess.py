import warnings
from functools import wraps
from datetime import datetime, time
from collections.abc import Callable


import pandas as pd
import geopandas as gpd
from starlette.concurrency import run_in_threadpool

from toolbox.models import State
from toolbox.configs import CONFIG
from toolbox.tools import find_column
from toolbox.access import ReadDBData
from toolbox.dataops import tracks as track_checks
from toolbox.spatial_mgr import SpatialOps
from toolbox.exceptions import NoRecordsFound

warnings.filterwarnings(action='ignore')


def create_timestamp(gps_time: str):
    try:
        gps_time = datetime.strptime(gps_time, "%m/%d/%Y %H:%M:%S")
    except ValueError:
        return None

    return gps_time


def _keep_valid_tracks(tracks_df: gpd.GeoDataFrame, should_filter: bool) -> gpd.GeoDataFrame:
    """Drop rows with unreadable coordinates/speed and, when asked, invalid tracks (blocking pandas work).

    What it dropped is left on the result's `.attrs` (see toolbox/dataops/tracks.py), so the tool that asked for
    the tracks can tell the person when most of the file was left out."""
    # Name every missing column at once, as a clear 422 about the data, not "lat not found in MLoS data".
    track_checks.require_track_columns(tracks_df, should_filter, find_column=find_column)
    rows_read = len(tracks_df)
    pattern = rf"{CONFIG.get('REGEX').get('COORD_PATTERN')}"
    latitude, longitude, speed = [
        find_column(tracks_df, col_name=col)
        for col in ['lat', 'lon', 'speed mps']
    ]

    mask = (
        tracks_df[latitude].astype(str).str.match(pattern) &
        tracks_df[longitude].astype(str).str.match(pattern) &
        tracks_df[speed].astype(str).str.match(pattern)
    )

    matched_tracks = tracks_df[mask].copy()
    matched_tracks[latitude] = matched_tracks[latitude].astype('float32')
    matched_tracks[longitude] = matched_tracks[longitude].astype('float32')
    matched_tracks[speed] = matched_tracks[speed].astype('float32')
    rows_readable = len(matched_tracks)

    if should_filter:
        stamp_col = find_column(matched_tracks, 'gps timestamp')
        time_format = "%m/%d/%Y %H:%M:%S"
        try:
            matched_tracks.loc[:, ['timestamp']] = pd.to_datetime(matched_tracks[stamp_col], format=time_format)
        except ValueError as error:
            raise track_checks.unreadable_timestamps(stamp_col, time_format, error) from error
        valid_mask = (
            (matched_tracks[speed]<1) &
            (matched_tracks['timestamp'].dt.hour>=7) &
            (matched_tracks['timestamp'].dt.hour<=16)
        )
        valid_tracks = matched_tracks[valid_mask].copy()
        valid_tracks.attrs[track_checks.FILTER_KEY] = track_checks.filter_summary(
            rows_read, rows_readable, len(valid_tracks), True)

        return valid_tracks

    matched_tracks.attrs[track_checks.FILTER_KEY] = track_checks.filter_summary(
        rows_read, rows_readable, rows_readable, False)
    return matched_tracks


def filter_valid_tracks(default_filter=True):
    def decorator(func: Callable):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            should_filter = kwargs.pop('apply_filter', default_filter)
            tracks_df: gpd.GeoDataFrame = await func(*args, **kwargs)
            # The filtering touches every row, so it runs in a worker thread, not on the event loop (hardening H7).
            return await run_in_threadpool(_keep_valid_tracks, tracks_df, should_filter)

        return wrapper
    return decorator


def preprocess_tracks(tracks: gpd.GeoDataFrame, aoi: list[State] | None = None) -> gpd.GeoDataFrame:
    """
    Filter Tracks for to within a target state boundary

    Parameters
    ------------
    tracks: GeoDataFrame of tracks
    aoi: AOI to clip the tracks

    Returns
    -------------
        GeoDataFrame | tuple[GeoDataFrame, GeoDataFrame]

    """

    table_name = CONFIG.get('DATASETS').get('state_boundary')
    states = [state.value for state in aoi] if aoi else None
    query_param = None if states is None else {"statename": states}
    boundary: gpd.GeoDataFrame = ReadDBData(table_name, True).read_data(query_param)
    clipped_tracks = SpatialOps.clip_dataset(tracks, boundary)
    if clipped_tracks.empty:
        raise NoRecordsFound('No Records', f'No Tracks within {", ".join(states)}')

    return clipped_tracks
