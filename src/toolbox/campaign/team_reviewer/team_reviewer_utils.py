from datetime import datetime, timedelta
from typing import Literal
import re

import numpy as np
import pandas as pd
import geopandas as gpd
import shapely
from pyproj import Geod
from shapely.geometry import Point
from geopy.distance import geodesic

from toolbox.tools import is_empty
from toolbox.access.read import ReadDBData


def create_unique_field(tracks_data: gpd.GeoDataFrame) -> pd.DataFrame:
    # A list of f-strings, not apply(axis=1) (which builds a Series per row) or astype(str) (which keeps a blank
    # as missing in pandas 3 rather than writing 'nan').
    tracks_data['unique_code'] = [
        f"{state}_{lga}_{ward}_{team}*{imei}" for state, lga, ward, team, imei in zip(*(
            tracks_data[column].tolist() for column in ['statename', 'lganame', 'wardname', 'Team Code', 'IMEI']))
    ]
    return tracks_data


def aggregate_tracks(tracks_data: gpd.GeoDataFrame, date_columns: dict[datetime, str]) -> pd.DataFrame:
    tracks_summary = tracks_data.groupby(by=[f'unique_code', 'track_date']).size().unstack().fillna(0)
    tracks_summary.rename(columns=date_columns, inplace=True)
    tracks_summary.reset_index(drop=False, names=f'unique_code', inplace=True)
    tracks_summary['total_tracks'] = tracks_summary.sum(numeric_only=True, axis=1)
    return tracks_summary


def retrieve_admin_values(tracks_data: pd.DataFrame) -> pd.DataFrame:
    tracks_data[f'unique_code'] = tracks_data[f'unique_code'].str.split('_')
    tracks_data.insert(0, 'statename', tracks_data[f'unique_code'].str[0])
    tracks_data.insert(1, 'lganame', tracks_data[f'unique_code'].str[1])
    tracks_data.insert(2, 'wardname', tracks_data[f'unique_code'].str[2])
    tracks_data.insert(3, 'code', tracks_data[f'unique_code'].str[3])
    tracks_data.drop(columns='unique_code', inplace=True)
    return tracks_data


def create_summary(summary_data: pd.DataFrame, summary_lv: Literal['state', 'lga', 'ward'], field: str, count_cols: list[str]) -> pd.DataFrame:
    cols_map = {
        'state': ['statename'],
        'lga': ['statename', 'lganame'],
        'ward': ['statename', 'lganame', 'wardname'],
    }

    agg_dict = {col: 'sum' for col in count_cols}
    agg_dict[field] = 'nunique'
    if 'work_days' in summary_data.columns:
        summary_data['max_days'] = summary_data['work_days']
        summary_data['min_days'] = summary_data['work_days']
        agg_dict['max_days'] = 'max'
        agg_dict['min_days'] = 'min'

    group_cols = cols_map.get(summary_lv)
    summary = summary_data.groupby(by=group_cols).agg(agg_dict).reset_index()
    summary.rename(columns={field: 'teams'}, inplace=True)
    summary_columns: list[str] = group_cols + ['teams'] + count_cols + ['max_days', 'min_days']
    summary = summary.loc[:, summary_columns]
    return summary


def flag_tracks_duration_ratio(track_count: int, duration: float):
    tracks_buffer = track_count + 4 # adding a buffer to tracks

    if duration==0:
        return "Switched Off"
    ratio =  tracks_buffer/ duration
    if ratio < 0.3:
        return "Track Inconsistency"

    return None


def work_indicators_assessment(travel_distance: float, time_spent: float) -> str | None:
    if is_empty(travel_distance):
        return "Clustered Tracks"

    if is_empty(time_spent):
        return "No Tracking"

    # using a minimum threshold of 3 daily work hours
    if time_spent < 180:
        return "Low Work hours"

    return None


def covered_distance(group_tracks: gpd.GeoDataFrame) -> float:
    # Ensure tracks are sorted chronologically if you have a timestamp column
    # group_tracks = group_tracks.sort_values('timestamp')
    group_tracks.sort_values(by=['timestamp'], inplace=True)
    total_distance = 0.0

    # Extract coordinates as (lat, lon) for geopy
    # Assumes your CRS is geographic (e.g., EPSG:4326 / WGS84)
    coords = [(point.y, point.x) for point in group_tracks.geometry if isinstance(point, Point)]

    # Loop through pairs of points and accumulate the geodesic distance
    for i in range(len(coords) - 1):
        total_distance += geodesic(coords[i], coords[i+1]).meters

    return total_distance


def coverage_area(group_tracks: gpd.GeoDataFrame) -> float:
    """Calculates the area of the convex hull enclosing all tracks in square meters."""
    # 1. Project to a metric CRS (e.g., World Mercator EPSG:3395 or local UTM)
    gdf_metric = group_tracks.to_crs(32632)

    # 2. Combine all points into a single geometry collection and get the convex hull
    unified_geom = gdf_metric.geometry.union_all(method='coverage')
    convex_hull = unified_geom.convex_hull

    # 3. Return area in square meters
    return convex_hull.area


def daily_team_analysis(location: int, grouper: tuple[str, datetime], group_tracks: gpd.GeoDataFrame):
    team_code, analysis_date = grouper
    track_count = len(group_tracks)
    start_time, end_time = min(group_tracks['timestamp']), max(group_tracks['timestamp'])
    duration: timedelta = end_time - start_time
    duration_mins: float = duration.total_seconds() / 60
    distance = covered_distance(group_tracks)
    area = coverage_area(group_tracks)
    device_flag: str | None = flag_tracks_duration_ratio(track_count, duration_mins)
    work_rate_flag = work_indicators_assessment(distance, duration_mins)
    return {
        location: [team_code, analysis_date, track_count, start_time, end_time, duration_mins, distance, area,
                   device_flag, work_rate_flag]
    }


TEAM_DAY_COLUMNS = ['unique_code', 'analysis_date', 'track_count', 'start_time', 'end_time', 'duration_mins',
                    'distance_meters', 'coverage_area_sqm', 'device_flag', 'work_rate_flag']
_WGS84 = Geod(ellps='WGS84')


def summarise_team_days(field_tracks: gpd.GeoDataFrame) -> pd.DataFrame:
    """daily_team_analysis for every (unique_code, track_date) group at once, as one row per group in group order.

    The values are the ones daily_team_analysis gives group by group; the work is done on whole arrays instead:
    one projection for every point (not one per group), every step's geodesic distance in one pyproj call (the
    same WGS84 geodesic geopy uses), and every group's convex hull in one shapely call.
    """
    grouped = field_tracks.groupby(by=['unique_code', 'track_date'])
    sizes = grouped.size()
    n_groups = len(sizes)
    if n_groups == 0:
        return pd.DataFrame(columns=TEAM_DAY_COLUMNS)

    group_of_row = grouped.ngroup().to_numpy(dtype=float)  # NaN for a row whose key is missing (not in any group)
    in_group = ~np.isnan(group_of_row)
    group_of_row = np.where(in_group, group_of_row, -1).astype(np.int64)

    # Each group's rows in time order. Within a group this is the same sort daily_team_analysis does
    # (sort_values(['timestamp']), a quicksort over the group's rows in their original order), so points
    # with the same timestamp come out in the same order and the distance is the same.
    timestamps = field_tracks['timestamp'].values
    rows_in_group = np.flatnonzero(in_group)
    order = rows_in_group[np.argsort(group_of_row[rows_in_group], kind='stable')]
    bounds = np.concatenate([[0], np.cumsum(sizes.to_numpy())])
    for g in range(n_groups):
        segment = order[bounds[g]:bounds[g + 1]]
        order[bounds[g]:bounds[g + 1]] = segment[np.argsort(timestamps[segment], kind='quicksort')]

    # Distance: consecutive Points of the same group, as covered_distance walks them.
    geometry = field_tracks.geometry.to_numpy()
    is_point = (shapely.get_type_id(geometry) == 0) & ~shapely.is_empty(geometry)
    points = order[is_point[order]]
    point_group = group_of_row[points]
    same_group = point_group[1:] == point_group[:-1]
    start, end = points[:-1][same_group], points[1:][same_group]
    lon, lat = shapely.get_x(geometry), shapely.get_y(geometry)
    _, _, step = _WGS84.inv(lon[start], lat[start], lon[end], lat[end])
    distance = np.bincount(point_group[1:][same_group], weights=step, minlength=n_groups)

    # Coverage area: convex hull of each group's points in the metric CRS coverage_area uses.
    metric = field_tracks.geometry.to_crs(32632).to_numpy()
    coords, geom_index = shapely.get_coordinates(metric, return_index=True)
    coord_group = group_of_row[geom_index]
    keep = coord_group >= 0
    coords, coord_group = coords[keep], coord_group[keep]
    area = np.zeros(n_groups)  # a group with no geometry at all keeps 0, as an empty union's hull has
    if len(coord_group):
        # shapely wants the indices to run 0..k-1 with no gaps, so number the groups that have points.
        present, compact = np.unique(coord_group, return_inverse=True)
        by_group = np.argsort(compact, kind='stable')
        hulls = shapely.convex_hull(shapely.multipoints(coords[by_group], indices=compact[by_group]))
        area[present] = shapely.area(hulls)

    first, last = grouped['timestamp'].min(), grouped['timestamp'].max()
    rows = {}
    for g, ((team_code, analysis_date), track_count) in enumerate(sizes.items()):
        start_time, end_time = first.iat[g], last.iat[g]
        duration_mins = (end_time - start_time).total_seconds() / 60
        rows[g] = [team_code, analysis_date, int(track_count), start_time, end_time, duration_mins,
                   float(distance[g]), float(area[g]), flag_tracks_duration_ratio(int(track_count), duration_mins),
                   work_indicators_assessment(float(distance[g]), duration_mins)]
    return pd.DataFrame.from_dict(rows, orient='index', columns=TEAM_DAY_COLUMNS)


def missing_workday_analysis(workdays: int, activity_days: int, start_date: datetime):
    expected_days: timedelta = (datetime.now().date() - start_date)
    actual_days = min(expected_days.days, activity_days)
    diff = actual_days - workdays
    if diff <= 0:
        return None

    return f"Missed {diff} days"


def separate_code_imei(tracks_data: pd.DataFrame) -> pd.DataFrame:
    tracks_data['team_imei'] = tracks_data['code'].str.split('*')
    tracks_data.insert(3, 'team_code', tracks_data[f'team_imei'].str[0])
    tracks_data.insert(4, 'imei', tracks_data[f'team_imei'].str[1])
    tracks_data.drop(columns=['team_imei', 'code'], inplace=True)
    return tracks_data


def team_code_review(row: pd.Series, campaign_code: str):
    team_code: str = row['team_code']
    if pd.isnull(team_code):
        return None

    campaign_code = campaign_code.upper()
    team_code_pattern = r'^[A-Z]{2}-[A-Z0-9]{3}-[A-Z0-9]{3,4}-' + re.escape(campaign_code) + r'-\d{3}$'
    match = re.match(team_code_pattern, team_code, re.IGNORECASE)
    if match:
        return None

    raw_imei = row['imei']
    if is_empty(raw_imei):
        return "Invalid Team Code"

    if str(raw_imei).strip().upper().startswith('VBU'):
        return None

    return "Invalid Team Code"


def tracks_cleanup(tracks_data: gpd.GeoDataFrame):
    tracks_data['Team Code'] = tracks_data['Team Code'].str.replace('/', '-').str.replace('_', '-')
    tracks_data['Team Code'] = tracks_data['Team Code'].str.upper().str.replace(r'\s+', '', regex=True)
    tracks_data['IMEI'] = tracks_data['IMEI'].str.upper().str.replace(r'\s+', '', regex=True)

    required_fields = ['IMEI', 'Team Code', 'timestamp', 'track_date', 'Lat', 'Lon', 'Accuracy m', 'Speed mps', 'Track ID', 'geometry']
    tracks_data = tracks_data[required_fields]

    return tracks_data


VB_DEVICE_PREFIX = 'VBU-'


def normalize_team_code(code: pd.Series) -> pd.Series:
    """The same clean-up tracks_cleanup applies to every Team Code."""
    return code.astype(str).str.replace('/', '-').str.replace('_', '-').str.upper().str.replace(r'\s+', '', regex=True)


def match_vb_team_code(vb_mapping: pd.DataFrame, tracks_df: gpd.GeoDataFrame):
    """Give vaccine-buddy devices (IMEI 'VBU-<device id>') the team code the mapping assigns to
    their device id (mapping columns 'DEVICE ID' and 'TEAM').

    Matching ignores case, so it works whether or not the IMEI has been upper-cased already
    (tracks_cleanup does). Devices the mapping does not list, or lists without a team, keep
    the Team Code they came with. IMEIs and row order are left as they are."""
    imei = tracks_df['IMEI'].astype(str)
    is_vb = imei.str.upper().str.startswith(VB_DEVICE_PREFIX)
    if not is_vb.any():
        return tracks_df

    mapping = vb_mapping[['DEVICE ID', 'TEAM']].dropna(subset=['DEVICE ID', 'TEAM']).copy()
    mapping['key'] = mapping['DEVICE ID'].astype(str).str.strip().str.upper()
    mapping['team'] = normalize_team_code(mapping['TEAM'])
    mapping = mapping[mapping['team'] != ''].drop_duplicates(subset='key', keep='first')
    team_by_device = mapping.set_index('key')['team']

    device_id = imei[is_vb].str.upper().str[len(VB_DEVICE_PREFIX):].str.strip()
    mapped = device_id.map(team_by_device)

    updated_tracks = tracks_df.copy()
    updated_tracks.loc[is_vb, 'Team Code'] = mapped.where(mapped.notna(), tracks_df.loc[is_vb, 'Team Code'])
    return updated_tracks


def get_admin_names(tracks_data: gpd.GeoDataFrame):
    admin_map = ReadDBData('team_code', False).read_data()
    enriched = tracks_data.merge(
        admin_map[['statename', 'lganame', 'wardname', 'concat']],
        left_on='admincode', right_on='concat', how='left'
    )

    admin_enriched = enriched.loc[enriched['statename'].notna()]
    pending_enriched = enriched.loc[enriched['statename'].isna()]
    pending_enriched.drop(columns=['statename', 'lganame', 'wardname'], inplace=True)

    boundary = ReadDBData('wards', True).read_data()
    geo_enriched = pending_enriched.sjoin(
        boundary[['statename', 'lganame', 'wardname', 'geometry']],
        how='left',
        predicate='intersects'
    )

    enriched_tracks = pd.concat([admin_enriched, geo_enriched], ignore_index=True)
    enriched_tracks.drop(columns=['index_right'], inplace=True)

    return enriched_tracks


def build_tracks_admin_code(team_code: str):
    if pd.isna(team_code):
        return None

    code_parts = team_code.split('-')
    admin_parts = code_parts[0:3]
    return "".join(admin_parts)