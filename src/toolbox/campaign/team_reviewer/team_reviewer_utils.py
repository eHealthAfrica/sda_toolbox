from datetime import datetime, timedelta
from typing import Literal
import logging
import re
from difflib import SequenceMatcher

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


def placement_by_unique_code(tracks_data: pd.DataFrame) -> pd.Series:
    """How each unique_code's admin names were found: its tracks' common placement, or 'Hybrid' when they differ."""
    methods = tracks_data.groupby('unique_code')['placement'].agg(lambda found: found.iloc[0] if found.nunique() == 1 else HYBRID)
    return methods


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


INVALID_TEAM_CODE = 'Invalid Team Code'
_BLANK_CODES = {'', 'NAN', 'NONE', 'NULL'}


# Matching an unknown LGA or ward code to a real one by name. A match must score at least MIN and lead the next best
# by at least MARGIN (or, between near-equals, win a finer comparison by TIEBREAK_MARGIN), else the code is left
# unmatched (and the team placed by location). Starting values, to be tuned on real invalid codes.
NAME_MATCH_MIN_SCORE = 0.85
NAME_MATCH_MARGIN = 0.15
NAME_MATCH_TIEBREAK_MARGIN = 0.1
ABBREVIATION_BONUS = 0.25   # the code's letters appear in order in the name, starting with its first letter


def _squash(text) -> str:
    return re.sub(r'[^A-Z0-9]', '', str(text).upper())


def _is_subsequence(letters: str, word: str) -> bool:
    remaining = iter(word)
    return all(letter in remaining for letter in letters)


def name_match_score(text: str, code: str, name: str) -> float:
    """How well an unknown code (`text`) matches a real area's code and name, 0 to 1.25.

    The best of its similarity to the area's code and to its name (difflib ratio, ignoring case, spaces and
    punctuation), plus a bonus when it reads as an abbreviation of the name: KRM for Kareram."""
    text, code, name = _squash(text), _squash(code), _squash(name)
    if not text or not name:
        return 0.0
    score = max(SequenceMatcher(None, text, code).ratio(), SequenceMatcher(None, text, name).ratio())
    if len(text) >= 2 and text[0] == name[0] and _is_subsequence(text, name):
        score += ABBREVIATION_BONUS
    return score


def _closeness(text: str, code: str, name: str) -> float:
    """A finer score used only between candidates name_match_score cannot separate: it weighs the code and the
    name together (not the better of the two) and favours the name the text spells more of, so NGM is Ngamma
    (NGA), not Ngulabamma (NGU)."""
    text, code, name = _squash(text), _squash(code), _squash(name)
    score = 0.5 * SequenceMatcher(None, text, code).ratio() + 0.5 * SequenceMatcher(None, text, name).ratio()
    if len(text) >= 2 and name and text[0] == name[0] and _is_subsequence(text, name):
        score += ABBREVIATION_BONUS + 0.15 * len(text) / len(name)
    return score


def best_name_match(text: str, options: list[tuple[str, str]]) -> str | None:
    """The code of the (code, name) option `text` matches clearly best, or None when none does.

    The best option must score at least NAME_MATCH_MIN_SCORE. If it leads the next by NAME_MATCH_MARGIN it wins; if
    it does not, the options within that margin of it are separated by _closeness, which must lead by
    NAME_MATCH_TIEBREAK_MARGIN."""
    if len(_squash(text)) < 2 or not options:
        return None
    scored = sorted(((name_match_score(text, code, name), code, name) for code, name in options), reverse=True)
    best_score, best_code, _ = scored[0]
    if best_score < NAME_MATCH_MIN_SCORE:
        return None
    runner_up = scored[1][0] if len(scored) > 1 else 0.0
    if best_score - runner_up >= NAME_MATCH_MARGIN:
        return best_code
    close = sorted(((_closeness(text, code, name), code)
                    for score, code, name in scored if best_score - score < NAME_MATCH_MARGIN), reverse=True)
    if len(close) == 1 or close[0][0] - close[1][0] >= NAME_MATCH_TIEBREAK_MARGIN:
        return close[0][1]
    return None


class TeamCodeBook:
    """The team code map as three lookups, so a team code can be checked state -> LGA -> ward.

    A team code is checked against the map's own codes (columns statecode, lgacode, wardcode), not against where
    its tracks fell: vaccination teams cross ward and LGA boundaries, so the place a device was seen can
    differ from the place its code names. Ward codes are 3 to 6 characters and some contain a hyphen
    (GND-I, Mar-33), so a ward code is whatever sits between the LGA code and the campaign code.
    Matching ignores case and surrounding spaces."""

    def __init__(self, admin_map: pd.DataFrame):
        admin_map = admin_map.reset_index(drop=True)
        columns = ['statecode', 'lgacode', 'wardcode']
        codes = admin_map[columns].astype(str).apply(lambda column: column.str.strip().str.upper())
        codes = codes[(admin_map[columns].notna() & (codes != '')).all(axis=1)].drop_duplicates()
        self.states: set[str] = set(codes['statecode'])
        self.lgas: set[tuple[str, str]] = set(zip(codes['statecode'], codes['lgacode']))
        self.wards: set[tuple[str, str, str]] = set(zip(codes['statecode'], codes['lgacode'], codes['wardcode']))

        # The names behind the codes, for placing a team by what its code says (the first row wins a repeated key).
        named = admin_map.loc[codes.index]
        text = lambda column: named[column].fillna('').astype(str).str.strip() if column in named else pd.Series('', index=named.index)
        statename, lganame, wardname = text('statename'), text('lganame'), text('wardname')
        self.state_names: dict[str, str] = {}
        self.lga_names: dict[tuple[str, str], str] = {}
        self.ward_names: dict[tuple[str, str, str], str] = {}
        for index, (state, lga, ward) in zip(codes.index, zip(codes['statecode'], codes['lgacode'], codes['wardcode'])):
            self.state_names.setdefault(state, statename[index])
            self.lga_names.setdefault((state, lga), lganame[index])
            self.ward_names.setdefault((state, lga, ward), wardname[index])
        self._lgas_of: dict[str, list[tuple[str, str]]] = {}
        self._wards_of: dict[tuple[str, str], list[tuple[str, str]]] = {}
        for (state, lga), name in self.lga_names.items():
            self._lgas_of.setdefault(state, []).append((lga, name))
        for (state, lga, ward), name in self.ward_names.items():
            self._wards_of.setdefault((state, lga), []).append((ward, name))

    def _ward_in(self, state: str, lga: str, parts: list[str]) -> str | None:
        # The longest run of sections after the LGA code that is a ward of that LGA (ward codes can hold a hyphen).
        for end in range(len(parts), 2, -1):
            ward = '-'.join(parts[2:end])
            if (state, lga, ward) in self.wards:
                return ward
        return None

    def match_lga(self, state: str, text: str) -> str | None:
        return best_name_match(text, self._lgas_of.get(state, []))

    def match_ward(self, state: str, lga: str, text: str) -> str | None:
        return best_name_match(text, self._wards_of.get((state, lga), []))

    def names(self, state: str | None, lga: str | None, ward: str | None) -> tuple[str | None, str | None, str | None]:
        """The state, LGA and ward names for codes TeamCodeBook.locate found (None for a level not given)."""
        return (self.state_names.get(state) if state else None,
                self.lga_names.get((state, lga)) if lga else None,
                self.ward_names.get((state, lga, ward)) if ward else None)

    def locate(self, team_code) -> tuple[str | None, str | None, str | None]:
        """The (state, LGA, ward) codes a team code names, read left to right as far as the map knows them.

        Everything after the first part the map does not know is None, so 'BO-MAF-TGAMA-SNIPDS-002' gives
        ('BO', 'MAF', None) and a bare team number such as '025' gives (None, None, None). The ward is the longest run
        of sections after the LGA code that is a ward of that LGA, since ward codes can contain a hyphen."""
        if team_code is None or pd.isnull(team_code) or str(team_code).strip().upper() in _BLANK_CODES:
            return None, None, None
        parts = str(team_code).strip().upper().split('-')
        state = parts[0]
        if state not in self.states:
            return None, None, None
        if len(parts) < 2 or (state, parts[1]) not in self.lgas:
            return state, None, None
        lga = parts[1]
        return state, lga, self._ward_in(state, lga, parts)

    @classmethod
    def from_db(cls) -> 'TeamCodeBook | None':
        return cls.build(ReadDBData('team_code', False).read_data())

    @classmethod
    def build(cls, admin_map: pd.DataFrame | None) -> 'TeamCodeBook | None':
        """None when the map has no code columns, so the review falls back to the code's shape alone."""
        if admin_map is None or not {'statecode', 'lgacode', 'wardcode'}.issubset(admin_map.columns):
            logging.warning('The team code map has no statecode/lgacode/wardcode columns; '
                            'team codes are checked for their shape only')
            return None
        return cls(admin_map)


def team_code_issue(team_code: str | None, campaign_code: str, book: TeamCodeBook | None = None) -> str | None:
    """Why a team code is invalid, or None when it is valid.

    The code is read left to right: state code, then LGA code, then ward code, and the first part the team code
    map does not know is the reason. Then the end of the code: the campaign code and a 3-digit team number.
    Without a book only the shape is checked. The ward is what sits between the LGA code and the campaign code,
    so it can be found only once the end of the code has the right shape; a wrong end is reported before the ward.
    """
    if team_code is None or pd.isnull(team_code) or str(team_code).strip().upper() in _BLANK_CODES:
        return 'Team code missing'

    code = str(team_code).strip().upper()
    campaign = campaign_code.strip().upper()
    parts = code.split('-')
    state = parts[0]
    lga = parts[1] if len(parts) > 1 else ''

    if book is not None:
        if state not in book.states:
            return f"Invalid state code '{state}'"
        if len(parts) < 2:
            return 'LGA code missing'
        if (state, lga) not in book.lgas:
            return f"Invalid LGA code '{lga}' for state {state}"
    else:
        if not re.fullmatch(r'[A-Z]{2}', state):
            return f"Invalid state code '{state}'"
        if len(parts) < 2:
            return 'LGA code missing'
        if not re.fullmatch(r'[A-Z0-9]{3}', lga):
            return f"Invalid LGA code '{lga}'"

    tail = re.fullmatch(rf'(?P<body>.+)-{re.escape(campaign)}-(?P<team>[^-]+)', code)
    if tail is None:
        # The end of the code does not carry the campaign code; say which of the two sections is wrong.
        loose = re.fullmatch(r'(?P<body>.+)-(?P<campaign>[^-]+)-(?P<team>[^-]+)', code)
        if loose is None or loose.group('body').count('-') < 2:
            return 'Ward code, campaign code or team number missing'
        return f'Campaign code is not {campaign_code.strip()}'
    if tail.group('body').count('-') < 2:
        return 'Ward code missing'
    if not re.fullmatch(r'\d{3}', tail.group('team')):
        return 'Team number is not 3 digits'

    ward = tail.group('body').split('-', 2)[2]
    if book is not None:
        if (state, lga, ward) not in book.wards:
            return f"Invalid ward code '{ward}' for LGA {state}-{lga}"
    elif not re.fullmatch(r'[A-Z0-9][A-Z0-9-]{2,5}', ward):
        return f"Invalid ward code '{ward}'"

    return None


def _is_vb_imei(raw_imei) -> bool:
    return not is_empty(raw_imei) and str(raw_imei).strip().upper().startswith('VBU')


def review_team_codes(daily_summary: pd.DataFrame, campaign_code: str, book: TeamCodeBook | None = None) -> pd.DataFrame:
    """The team_code_flag ('Invalid Team Code' or None) and team_code_issue (the reason) for every row.

    Vaccine-buddy devices (IMEI VBU...) are never flagged. A row with no team code at all is not flagged either
    (as before). Each distinct code is checked once, not once per row."""
    reasons = {code: team_code_issue(code, campaign_code, book)
               for code in daily_summary['team_code'].dropna().unique()}
    issue = daily_summary['team_code'].map(reasons).astype(object)
    exempt = daily_summary['imei'].map(_is_vb_imei).astype(bool)
    issue = issue.where(~exempt & issue.notna(), None)
    flag = pd.Series([INVALID_TEAM_CODE if reason else None for reason in issue], index=issue.index, dtype=object)
    return pd.DataFrame({'team_code_flag': flag, 'team_code_issue': issue})


def team_code_review(row: pd.Series, campaign_code: str, book: TeamCodeBook | None = None):
    """The flag for one row: 'Invalid Team Code', or None when the code is valid, absent or from a vaccine-buddy device."""
    if pd.isnull(row['team_code']) or _is_vb_imei(row['imei']):
        return None
    return INVALID_TEAM_CODE if team_code_issue(row['team_code'], campaign_code, book) else None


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


# How far from a track a ward of the state/LGA its team code names can be and still be taken as where the team was.
# A code that names the LGA is trusted over where the tracks fell (a team can record tracks well away from its
# LGA), so its limit is wide; one that names only the state is moved only when the tracks are near its border.
NEARBY_LGA_METERS = 100_000
NEARBY_STATE_METERS = 5_000
_METRIC_CRS = 32632                 # the metric CRS coverage_area uses
_ADMIN_NAMES = ['statename', 'lganame', 'wardname']
BY_TEAM_CODE, BY_LOCATION, HYBRID, NAME_MATCH = 'By team code', 'By location', 'Hybrid', 'Hybrid (name match)'


def _upper(values: pd.Series) -> pd.Series:
    return values.astype(str).str.strip().str.upper()


def _misplaced_rows(located: pd.DataFrame) -> pd.Series:
    """Rows whose team code names a state (and maybe an LGA) that the place they were found in is not in.

    `located` has the state/LGA/ward names found by location plus _want_state and _want_lga, the names the team
    code gives (None for a part the code does not name). A row whose code names nothing is never misplaced."""
    constrained = located['_want_state'].notna()
    in_state = _upper(located['statename']) == located['_want_state']
    in_lga = located['_want_lga'].isna() | (_upper(located['lganame']) == located['_want_lga'])
    return constrained & ~(in_state & in_lga)


def get_admin_names(tracks_data: gpd.GeoDataFrame, admin_map: pd.DataFrame | None = None,
                    boundary: gpd.GeoDataFrame | None = None):
    """Put a state, LGA and ward name on every track, reading the team code first and the location second.

    A team code is read state -> LGA -> ward against the team code map (TeamCodeBook.locate):
      - all three codes known: the names are the map's, whatever the location says. Teams cross boundaries, so
        where a team's tracks fall can differ from where its code puts it.
      - only the state, or the state and LGA, known (the ward code is wrong, e.g. BO-MAF-TGAMA-SNIPDS-002): the
        track is placed by location. If that falls outside the state/LGA the code names, the closest ward of that
        LGA (within NEARBY_LGA_METERS) or, when only the state is known, of that state (within NEARBY_STATE_METERS)
        is used instead; failing that, the location stands.
      - no part known (a bare team number such as 025, or an unknown state code): placed by location alone.
    A ward (or LGA) code the map does not know is first matched by name to the closest real one in the state/LGA the
    code names (best_name_match): KRM in Magumeri is Kareram. That needs no location.
    The `placement` column says which it was for each track: 'By team code', 'Hybrid (name match)', 'Hybrid' (the
    code gave the state or LGA and the location, or a boundary nearby, gave the rest) or 'By location'.
    The ward boundaries are read only when some track needs them."""
    if admin_map is None:
        admin_map = ReadDBData('team_code', False).read_data()
    book = TeamCodeBook.build(admin_map)
    if book is None:
        return _admin_names_by_concat(tracks_data, admin_map)

    tracks = tracks_data.reset_index(drop=True)
    tracks['_track'] = tracks.index
    # Team codes repeat on every track point, so each distinct code is read once.
    places = {code: _read_team_code(book, code) for code in tracks['Team Code'].dropna().unique()}

    def from_code(position: int) -> pd.Series:
        return tracks['Team Code'].map({code: place[position] for code, place in places.items()})

    for position, column in enumerate(_ADMIN_NAMES):
        tracks[column] = from_code(position)
    tracks['_want_state'], tracks['_want_lga'] = from_code(3), from_code(4)
    matched_by_name = from_code(5).fillna(False).astype(bool)
    by_code = tracks['wardname'].notna()
    tracks['placement'] = np.where(matched_by_name, NAME_MATCH, BY_TEAM_CODE)
    if by_code.all():
        return tracks.drop(columns=['_track', '_want_state', '_want_lga'])

    coded, pending = tracks.loc[by_code], tracks.loc[~by_code].drop(columns=_ADMIN_NAMES)
    if boundary is None:
        boundary = ReadDBData('wards', True).read_data()
    wards = boundary[_ADMIN_NAMES + ['geometry']]
    located = pending.sjoin(wards, how='left', predicate='intersects').drop(columns='index_right')
    located = located.reset_index(drop=True)   # a point on two boundaries is on two rows, as it has always been

    misplaced = _misplaced_rows(located).to_numpy()
    # A track found inside the state/LGA its code names is placed by both; one the code does not reach is by location.
    located['placement'] = np.where(located['_want_state'].notna() & ~misplaced, HYBRID, BY_LOCATION)
    if misplaced.any():
        boundary_state, boundary_lga = _upper(wards['statename']), _upper(wards['lganame'])
        for (want_state, want_lga), group in located.loc[misplaced].groupby(
                ['_want_state', '_want_lga'], dropna=False, sort=False):
            candidates = wards.loc[boundary_state == want_state]
            if isinstance(want_lga, str):
                candidates = candidates.loc[boundary_lga.loc[candidates.index] == want_lga]
            if candidates.empty:
                logging.warning('No ward boundary is named %s%s, so team codes naming it are placed by location',
                                want_state, f' / {want_lga}' if isinstance(want_lga, str) else '')
                continue
            points = gpd.GeoDataFrame(geometry=group.geometry.to_crs(_METRIC_CRS), crs=_METRIC_CRS)
            nearest = points.sjoin_nearest(candidates.to_crs(_METRIC_CRS), how='inner',
                                           max_distance=NEARBY_LGA_METERS if isinstance(want_lga, str)
                                           else NEARBY_STATE_METERS)
            nearest = nearest.loc[~nearest.index.duplicated(keep='first')]
            located.loc[nearest.index, _ADMIN_NAMES] = nearest[_ADMIN_NAMES].to_numpy()
            located.loc[nearest.index, 'placement'] = HYBRID

    enriched = pd.concat([coded, located]).sort_values('_track', kind='stable')
    return enriched.drop(columns=['_track', '_want_state', '_want_lga']).reset_index(drop=True)


def _ward_text(parts: list[str]) -> str:
    """The ward section of a team code that has the usual end (campaign code, team number); empty when there is none."""
    if len(parts) >= 5:
        return '-'.join(parts[2:-2])
    return parts[2] if len(parts) == 4 else ''


def _read_team_code(book: TeamCodeBook, code) -> tuple:
    """(state name, LGA name, ward name, state name wanted, LGA name wanted, matched by name) for one team code.

    The first three are filled only when the code is known down to the ward; the next two are the upper-cased state
    and LGA names the code names, used to tell whether a track's location agrees with the code.
    An LGA or ward code the map does not know is matched by name to the closest real one when one is clearly closest
    (best_name_match), within the state / LGA the code does name; the last item says that happened."""
    state, lga, ward = book.locate(code)
    by_name = False
    if state and not ward:
        parts = str(code).strip().upper().split('-')
        if lga is None and len(parts) > 1:
            lga = book.match_lga(state, parts[1])
            by_name = lga is not None
            if lga:
                ward = book._ward_in(state, lga, parts)
        if lga and not ward:
            ward = book.match_ward(state, lga, _ward_text(parts))
            by_name = by_name or ward is not None
    state_name, lga_name, ward_name = book.names(state, lga, ward)
    named = (state_name, lga_name, ward_name) if ward else (None, None, None)
    return (*named, state_name.upper() if state_name else None, lga_name.upper() if lga_name else None, by_name and bool(ward))


def _admin_names_by_concat(tracks_data: gpd.GeoDataFrame, admin_map: pd.DataFrame):
    """The earlier placement, used only when the team code map has no code columns: the first three sections of the
    team code against the map's concat column, then location for what that did not place."""
    tracks_data = tracks_data.copy()
    tracks_data['admincode'] = [build_tracks_admin_code(code) for code in tracks_data['Team Code'].tolist()]
    enriched = tracks_data.merge(
        admin_map[['statename', 'lganame', 'wardname', 'concat']],
        left_on='admincode', right_on='concat', how='left'
    )

    enriched['placement'] = np.where(enriched['statename'].notna(), BY_TEAM_CODE, BY_LOCATION)
    pending_enriched = enriched.loc[enriched['statename'].isna()]
    if pending_enriched.empty:
        return enriched

    admin_enriched = enriched.loc[enriched['statename'].notna()]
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