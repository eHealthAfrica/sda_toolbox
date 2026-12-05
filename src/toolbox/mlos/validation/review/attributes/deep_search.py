from itertools import chain
from collections import defaultdict
from collections.abc import Iterable
from functools import lru_cache
from typing import Literal
from enum import Enum
import logging
import re

import numpy as np
import pandas as pd
from tqdm import tqdm
from fuzzywuzzy import fuzz
from geopy.distance import geodesic
from rapidfuzz import process as rf_process
from rapidfuzz.distance import Indel

from toolbox.utils import timer
from toolbox.configs import CONFIG
from toolbox.mlos import get_admin_col
from toolbox.tools import coords_are_valid
from toolbox.spatial_mgr import GeomColumns
from toolbox.exceptions import MissingConfiguration, DataError


class DuplicateType(Enum):
    IS_SAME = 1
    IS_SIMILAR = 2
    NOT_DUPLICATE = 3
    IS_MIXED = 4


def flatten_issues_data(data: list[list[tuple[str, ...]]]):
    actions = {}
    removing = []
    reviewing = []
    potential = []
    for ward_data in data:
        for issue_result in ward_data:
            action = issue_result[-3]
            settlements = list(issue_result[:-3])
            if action == 'Duplicate Remove':
                removing.extend(settlements)
            elif action == 'Potential Duplicate Review':
                potential.extend(settlements)
            else:
                reviewing.extend(settlements)

    actions['remove'] = list(set(removing))
    actions['review'] = list(set(reviewing))
    actions['potential'] = list(set(potential))
    return actions


def group_settlement_by_admin(master_data: pd.DataFrame, unique_col: str)-> list[list[str]]:
    _state, lga_col, ward_col  = [get_admin_col(master_data, lvl) for lvl in ['state', 'lga', 'ward']]
    # f-strings, not astype(str): pandas 3 keeps a blank as missing there, and groupby would drop the settlement.
    master_data['ward_code'] = [f"{lga}_{ward}" for lga, ward in zip(master_data[lga_col].tolist(), master_data[ward_col].tolist())]

    return [ward.tolist() for _, ward in master_data.groupby('ward_code')[unique_col]]


def parse_unique_settlement_name(record: str):
    """Generates a new settlement name from the provided record

    Args:
        record (str): Settlement Name

    Returns:
        str: New Settlement Name
    """
    if not isinstance(record, str):
        raise ValueError(f'Settlement name {record} is not a string')

    return record.split('_')[-1]


SUFFIX_PATTERN = re.compile(
    r'\b(?:[A-Z]|[1-9]|(?=[MDCLXVI])M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3}))\b', re.IGNORECASE)


@lru_cache(maxsize=None)
def has_suffix(text: str) -> bool:
    return bool(SUFFIX_PATTERN.search(text))


# How fuzzywuzzy's token_sort_ratio prepares a name (utils.full_process with force_ascii, then tokens sorted):
# drop the characters 128-255, turn every non-word character into a space, lower-case, strip.
_LATIN1_HIGH = dict.fromkeys(range(128, 256))
_NON_WORD = re.compile(r"(?ui)\W")

# Rows of a ward's score matrix computed at a time: bounds memory to CHUNK_ROWS x ward size for a huge ward.
CHUNK_ROWS = 2048


@lru_cache(maxsize=None)
def _token_sort_key(name: str) -> str:
    text = _NON_WORD.sub(' ', name.translate(_LATIN1_HIGH)).lower().strip()
    return ' '.join(sorted(text.split()))


def token_sort_scores(keys_a: list[str], keys_b: list[str]) -> np.ndarray:
    """fuzz.token_sort_ratio for every (a, b) pair of already-prepared keys (see _token_sort_key), as an int matrix.

    Gives the same scores as fuzzywuzzy with python-Levenshtein, whose ratio is the normalised Indel similarity
    1 - distance / (len a + len b), rounded half-to-even; equal keys score 100 (even when both are empty) and an
    empty key against a non-empty one scores 0. rapidfuzz computes the distances in C, across all cores.
    """
    distance = rf_process.cdist(keys_a, keys_b, scorer=Indel.distance, dtype=np.int32, workers=-1)
    len_a = np.fromiter(map(len, keys_a), dtype=np.int64, count=len(keys_a))[:, None]
    len_b = np.fromiter(map(len, keys_b), dtype=np.int64, count=len(keys_b))[None, :]
    with np.errstate(divide='ignore', invalid='ignore'):
        scores = np.rint(100 * (1 - distance / (len_a + len_b)))
    scores[(len_a == 0) | (len_b == 0)] = 0

    ids = {}
    ids_a = np.array([ids.setdefault(k, len(ids)) for k in keys_a])[:, None]
    ids_b = np.array([ids.setdefault(k, len(ids)) for k in keys_b])[None, :]
    scores[ids_a == ids_b] = 100
    return scores.astype(np.int32)


def find_similar_pairs(names: list[str], threshold: int) -> list[tuple[int, int, int]]:
    """Every (i, j, score) with i < j that direct_compare_settlements would call a duplicate, in (i, j) order.

    That is: the same name (score 100), or, when neither name has a suffix, a token_sort_ratio of at least
    `threshold`. Only the names without a suffix are scored, a block of rows at a time.
    """
    found: list[tuple[int, int, int]] = []

    by_name: dict[str, list[int]] = defaultdict(list)
    for index, name in enumerate(names):
        by_name[name].append(index)
    for indexes in by_name.values():
        found.extend((i, j, 100) for n, i in enumerate(indexes) for j in indexes[n + 1:])

    candidates = np.array([i for i, name in enumerate(names) if not has_suffix(name)], dtype=np.int64)
    if len(candidates) >= 2:
        keys = [_token_sort_key(names[i]) for i in candidates]
        for start in range(0, len(candidates), CHUNK_ROWS):
            stop = min(start + CHUNK_ROWS, len(candidates))
            scores = token_sort_scores(keys[start:stop], keys[start:])
            rows, cols = np.nonzero(scores >= threshold)
            cols_abs = cols + start
            keep = cols_abs > rows + start
            rows, cols, cols_abs = rows[keep], cols[keep], cols_abs[keep]
            for r, c, ca in zip(rows.tolist(), cols.tolist(), cols_abs.tolist()):
                i, j = int(candidates[r + start]), int(candidates[ca])
                if names[i] != names[j]:  # the same name was already listed above
                    found.append((i, j, int(scores[r, c])))

    found.sort(key=lambda item: (item[0], item[1]))
    return found


@lru_cache
def direct_compare_settlements(*settlements, threshold: int) -> tuple[DuplicateType, int]:
    logging.info('Settlement pair similarity test')
    settlement_1, settlement_2 = settlements
    if settlement_1 == settlement_2:
        return DuplicateType.IS_SAME, 100

    score = fuzz.token_sort_ratio(settlement_1, settlement_2)
    if any(has_suffix(set_name) for set_name in [settlement_1, settlement_2]):
        return DuplicateType.NOT_DUPLICATE, score

    if score >= threshold:
        return DuplicateType.IS_SIMILAR, score

    return DuplicateType.NOT_DUPLICATE, score


def update_master_data(master_data: pd.DataFrame, admin_col: str, settlement_action_map: dict[str, list[str]]):
    for action, settlements in settlement_action_map.items():
        master_data.loc[master_data[admin_col].isin(settlements), ['Action']] = action

    return master_data


def manage_checked_pairs(reviewed_pairs: list):
    """The [settlement 1, settlement 2] of every pair reviewed so far.

    Each reviewed record is [settlement 1, settlement 2, review, score, distance, source1, source2]. This
    used to cut the flattened records every 5 values, which stopped lining up once the two source values
    were added, so a pair was no longer recognised when it came round again the other way.
    """
    return [list(record[:2]) for record in reviewed_pairs]

# def get_sources(df: pd.DataFrame, unique_col: str, ref_col: str,  *pair)-> list:
#     name1, name2 = pair
#     col_index = df.columns.get_loc(ref_col)
#     matched_indexes = df.index[df[unique_col]==name1].tolist()
#     name1_index = matched_indexes[0]
#     name1_source = df.iloc[name1_index, col_index]
#     name2_matched_index = df.index[df[unique_col]==name2].tolist()
#     if len(name2_matched_index) > 1:
#         if name1_index in name2_matched_index:
#             cleaned_result = name2_matched_index.remove(na)

def _source_text(values: Iterable) -> str:
    """The source values of one settlement as text: blanks are left out and numbers are written as they are.

    A settlement with no source gives an empty string. Joining the raw values failed ("expected str
    instance, float found") on any file where a Source cell was empty or numeric.
    """
    texts = []
    for value in values:
        if value is None or (isinstance(value, float) and value != value):
            continue
        text = str(value).strip()
        if text and text.lower() not in ('nan', 'none', '<na>', 'nat'):
            texts.append(text)
    return " | ".join(dict.fromkeys(texts))


def get_sources_unrefined(df: pd.DataFrame, unique_col: str, *pair) -> list[str]:
    try:
        settlement_pair = pair[0]
        sett1, sett2 = settlement_pair
        source_1: list = df.loc[df[unique_col] == sett1, 'Source'].tolist()
        source_2: list = df.loc[df[unique_col] == sett2, 'Source'].tolist()
    except KeyError as e:
        raise DataError('Missing attribute', f'Data is missing {e} Field')
    return [_source_text(source_1), _source_text(source_2)]


class SettlementLookup:
    """The rows, coordinates and sources of each unique code, read from the dataset once.

    Looking these up with a boolean mask per pair scanned the whole dataset every time a pair matched.
    The values and their order are the same as those scans gave: every row with the code, in row order.
    """

    def __init__(self, data: pd.DataFrame, unique_col: str, geo_cols: GeomColumns | None, cross_ref: bool):
        self._rows: dict[str, list[int]] = defaultdict(list)
        for position, code in enumerate(data[unique_col].tolist()):
            self._rows[code].append(position)
        self._coords = (data[[geo_cols.latitude, geo_cols.longitude]].values.tolist()
                        if geo_cols is not None else None)
        self._sources = data['Source'].tolist() if cross_ref and 'Source' in data.columns else None

    def _positions(self, code_1: str, code_2: str) -> list[int]:
        if code_1 == code_2:
            return self._rows.get(code_1, [])
        return sorted(self._rows.get(code_1, []) + self._rows.get(code_2, []))

    def coords(self, code_1: str, code_2: str) -> list[list[float]]:
        return [self._coords[p] for p in self._positions(code_1, code_2)]

    def sources(self, code_1: str, code_2: str) -> list[str]:
        if self._sources is None:
            raise DataError('Missing attribute', "Data is missing 'Source' Field")
        return [_source_text(self._sources[p] for p in self._rows.get(code, [])) for code in (code_1, code_2)]


def review_ward_settlement_for_duplicates(
        ward_codes: list[str], lookup: SettlementLookup,
        geo_cols: GeomColumns | None, threshold: int, cross_ref: bool)-> list | None:
    """Compare every pair of settlements in one ward (each pair once, in ward order) and review the similar ones."""
    if len(ward_codes) < 2:
        return None

    names = [parse_unique_settlement_name(code) for code in ward_codes]
    checked_pair = []
    reviewed = set()
    for i, j, score in find_similar_pairs(names, threshold):
        pair = [ward_codes[i], ward_codes[j]]
        # A code repeated in the ward (flagged by the input checks) would otherwise list the same pair again.
        if (pair[0], pair[1]) in reviewed or (pair[1], pair[0]) in reviewed:
            continue

        sources = lookup.sources(*pair) if cross_ref else [None, None]
        if geo_cols is None:
            pair += ['Duplicate Review', score, None] + sources
            checked_pair.append(pair)
            reviewed.add((pair[0], pair[1]))
            continue

        coords: list[list[float]] = lookup.coords(*pair)
        if not coords_are_valid(coords):
            pair += ['Duplicate Review', score, None] + sources
            checked_pair.append(pair)
            reviewed.add((pair[0], pair[1]))
            continue

        coord_1, coord_2 = coords[0], coords[1]
        distance_meters = round(geodesic(coord_1, coord_2).meters, 3)

        if distance_meters > 65:
            pair += ['Unlikely Potential Duplicate Review', score, distance_meters] + sources

        elif 10 < distance_meters < 65:
            pair += ['Duplicate Review', score, distance_meters] + sources

        else:
            pair += ['Duplicate Remove', score, distance_meters] + sources

        checked_pair.append(pair)
        reviewed.add((pair[0], pair[1]))

    return checked_pair if len(checked_pair) >= 1 else None


@timer(display=True)
def duplicate_deep_search_protocol(
        dataset: pd.DataFrame, unique_admin_col: str, threshold: int,
        geom_cols: GeomColumns, output: Literal['update', 'mapping'], cross_reference: bool) -> pd.DataFrame:

    try:
        logging.info('Using similarity protocol for duplicate search')

        unique_ward_grouping: list[list] = group_settlement_by_admin(dataset, unique_admin_col)
        geom_cols = geom_cols if geom_cols.latitude is not None else None
        if any(len(ward) >= 2 for ward in unique_ward_grouping):
            threshold = threshold if threshold else CONFIG['THRESHOLDS']['INTRA-WARD']
        lookup = SettlementLookup(dataset, unique_admin_col, geom_cols, cross_reference)

        # One ward at a time: the name scoring inside each ward already runs in C across every core (a thread
        # per ward only contended for the GIL).
        checked = [
            review_ward_settlement_for_duplicates(ward, lookup, geom_cols, threshold, cross_reference)
            for ward in tqdm(unique_ward_grouping, desc="Comparing Ward Settlement Pairs")
        ]

        final_checked = [data for data in checked if data is not None]
        if not final_checked:
            return pd.DataFrame()

        if output == 'update':
            action_map = flatten_issues_data(final_checked)
            checked_mlos = update_master_data(dataset, unique_admin_col, action_map)
            return checked_mlos
        else:
            return generate_mapping_table(final_checked)

    except KeyError as e:
        raise MissingConfiguration('Missing Config Info', f'{e}')


def generate_mapping_table(reviewed_data: list[tuple[str,...]])-> pd.DataFrame:
    columns = ['settlement 1', 'settlement 2', 'review', 'score', 'distance', 'source1', 'source2']
    reviewed_data = [outcome for outcome in reviewed_data if outcome is not None]
    flattened_data = chain.from_iterable(reviewed_data)
    reviewed_df = pd.DataFrame.from_records(flattened_data, columns=columns)
    reviewed_df['score'] = reviewed_df['score'].astype(int)
    reviewed_df['distance'] = reviewed_df['distance'].astype(float)
    reviewed_df['admin_names'] = reviewed_df['settlement 1'].str.split('_')
    index_map = {0: 'state', 1: 'lga', 2: 'ward'}

    for idx, col_name in index_map.items():
        reviewed_df[col_name] = reviewed_df.apply(lambda row: row['admin_names'][idx], axis=1)

    reviewed_df['settlement 1'] = reviewed_df['settlement 1'].apply(parse_unique_settlement_name)
    reviewed_df['settlement 2'] = reviewed_df['settlement 2'].apply(parse_unique_settlement_name)

    return reviewed_df.loc[:,
    ['state', 'lga', 'ward', 'settlement 1', 'settlement 2', 'score', 'distance', 'review', 'source1', 'source2']
    ].sort_values(by=['state', 'lga', 'ward', 'settlement 1', 'settlement 2'])


if __name__ == '__main__':
    from toolbox.mlos.mtools import construct_new_unique
    df = pd.read_excel(
        r"C:\Users\enyinnaya.nwaiwu\Downloads\20261023_Final Settlements List for November 2026 Campaign_v9.xlsx")
    # isolate duplicated and add concatenate into result
    # df = construct_new_unique(df, 'unique_code')
    geom = GeomColumns.get_geom_cols(df, True)
    df_checked = duplicate_deep_search_protocol(
        df,
        threshold=92,
        unique_admin_col='unique_code',
        geom_cols=geom,
        output='mapping',
        cross_reference=False
    )

    df_checked.to_excel(r"C:\Workspace\NEOC\NIPDs\NOV ROUND\November 2026 NIPDs Planned Settlements Duplicate Review 2.xlsx", index=False)
