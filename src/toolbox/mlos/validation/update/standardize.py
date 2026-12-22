import logging
import re
from functools import lru_cache
from typing import Any

import pandas as pd
from tqdm import tqdm
import geopandas as gpd
from fuzzywuzzy import process
from rapidfuzz import fuzz as rf_fuzz, process as rf_process, utils as rf_utils

from toolbox.configs import CONFIG
from toolbox.access import ReadDBData
from toolbox.models import State, Policy
from toolbox.exceptions import DataError
from toolbox.mlos import get_admin_col, AdminColumns


def get_team_code(source_team_code: Any):
    if pd.isna(source_team_code):
        return None

    team_code = str(source_team_code).split("/")[-1]
    return team_code


def compare_admin_data(row: pd.Series, admin_col: str, admin_names: list) -> str:
    admin_name = row[admin_col]
    match = process.extractBests(admin_name, admin_names, score_cutoff=80, limit=1)
    if not match:
        return admin_name

    return match[0][0]


# A Roman numeral of I, V and X only (1 to 39). L, C, D and M are left out: a ward lettered C or D is a letter.
_ROMAN = re.compile(r'(?=[ivx]+$)x{0,3}(ix|iv|v?i{0,3})')
_ROMAN_VALUES = {'i': 1, 'v': 5, 'x': 10}


def _roman_value(numeral: str) -> int:
    total = 0
    for here, after in zip(numeral, numeral[1:] + ' '):
        value = _ROMAN_VALUES[here]
        total += -value if after != ' ' and _ROMAN_VALUES[after] > value else value
    return total


@lru_cache(maxsize=200_000)
def _match_key(name: Any) -> tuple[str, str | None]:
    """The text an admin name is matched on, and the number it ends with (None when it ends in none).

    'Bauchi*Gamawa*Kafin Romi II' -> ('bauchi gamawa kafin romi 2', '2'): lower case and punctuation stripped as
    rapidfuzz's default_process does, and the last word of each '*' part read as a number when it is one, written
    in figures or in Roman numerals, so 'II', '2' and '02' compare as the same."""
    words = []
    for part in str(name).split('*'):
        part_words = rf_utils.default_process(part).split()
        if part_words:
            last = part_words[-1]
            if last.isdigit():
                part_words[-1] = str(int(last))
            elif _ROMAN.fullmatch(last):
                part_words[-1] = str(_roman_value(last))
        words.extend(part_words)
    number = words[-1] if words and words[-1].isdigit() else None
    return ' '.join(words), number


def compare_admin_data_ii(record_admin:str, admin_names: list, cutoff: int=80) -> str:
    """The closest of `admin_names` to `record_admin` (WRatio, as fuzzywuzzy's extractBests(limit=1) scored it,
    many times faster), or `record_admin` itself when none scores `cutoff` or more.

    A numbered name only ever matches the same number: Kafin Romi II matches Kafin Romi 2, never Kafin Romi 1 or 3,
    which otherwise score the same as each other (the numbers are a small part of the text). A name without a number
    never matches a numbered one (Udubo is not Udubo II). A numbered name can still match one without a number, on
    the score alone."""
    query, number = _match_key(record_admin)
    candidates = {}
    for name in admin_names:
        key, their_number = _match_key(name)
        if their_number is None or their_number == number:
            candidates[name] = key
    match = rf_process.extractOne(query, candidates, scorer=rf_fuzz.WRatio, processor=None, score_cutoff=cutoff)

    if not match:
        return record_admin

    return match[2]


def standardize_admin_records(dataset: pd.DataFrame, purpose: Policy):
    print('Data Cleanup and Standardization of Validation Dataset')
    admin_cols = {
        level: get_admin_col(dataset, level) for level # noqa
        in ['state', 'lga', 'ward', 'settlement']
    }

    admin: AdminColumns = AdminColumns(**admin_cols)
    dataset = dataset.loc[dataset[admin.state].notna()]

    states = dataset[admin.state].unique().tolist()
    if len(states) != 1:
        raise DataError('expected only one state',
                        f'state information on {", ".join(states)} found')

    state: State = State[states[0].title()]
    ward_data: pd.DataFrame = ReadDBData(
        CONFIG['DATASETS']['ward_boundary'], False).read_data({'statecode': state.state_code})

    # Todo: make a copy of ward_boundary data and create 2 concatenations State_LGA and State_LGA_Ward for better comparison
    ward_col = get_admin_col(ward_data, 'ward')
    wards = ward_data[ward_col].unique().tolist()
    tqdm.pandas(desc='checking ward names')
    #Todo: figure out how to filter and pass wards within the same LGA
    dataset[admin.ward] = dataset.progress_apply(compare_admin_data, args=(admin.ward, wards), axis=1)
    team_col = CONFIG['REMAPPERS'][purpose.value]['team_code']
    dataset[team_col] = dataset[team_col].apply(get_team_code)

    lga_col = get_admin_col(ward_data, 'lga')
    lgas = ward_data[lga_col].unique().tolist()
    tqdm.pandas(desc='checking lga names')
    dataset[admin.lga] = dataset.progress_apply(compare_admin_data, args=(admin.lga, lgas), axis=1)
    dataset.drop_duplicates(subset='unique_code', keep='first', inplace=True)

    return dataset


def _title_admin_name(value: Any) -> Any:
    """'KAFIN_ROMI' -> 'Kafin-Romi', 'GWALE II' -> 'Gwale II' (a closing Roman numeral stays in capitals, as the
    boundary writes it, instead of becoming 'Ii'). Anything that is not text (a blank, a numeric code) is kept."""
    if not isinstance(value, str):
        return value
    titled = value.title().replace('_', '-')
    head, space, last = titled.rpartition(' ')
    if space and _ROMAN.fullmatch(last.lower()):
        titled = f'{head} {last.upper()}'
    return titled


def standardize_admin(dataset: gpd.GeoDataFrame | pd.DataFrame, admin: AdminColumns | None) -> gpd.GeoDataFrame | pd.DataFrame:
    """Title-case the admin columns and turn underscores into hyphens, in place.

    A level the file has no column for (None, as the settlement often is) is skipped. Only text is changed: a
    numeric code or a blank stays as it was (`.str` would have raised on a numeric column and blanked the numbers in
    a mixed one)."""
    admin = admin if admin else AdminColumns.create_by_search(dataset)
    for admin_col in admin.__dict__.values():
        if admin_col is None:
            continue
        dataset[admin_col] = dataset[admin_col].map(_title_admin_name)

    return dataset


def standardize_admin_records_to_boundary(dataset: pd.DataFrame, admin: AdminColumns, boundary: pd.DataFrame) -> pd.DataFrame:
    logging.info('Standardize Admin Records')
    # Title case first: the names the boundary does not match (and the state, which is not matched) come out in the
    # same form as those it does.
    dataset = standardize_admin(dataset, admin)

    # 'State*LGA' and 'State*LGA*Ward' keys are built with zip + f-strings instead of row-wise apply: the same strings
    # (a blank still becomes 'nan'), without building a Series per row. The boundary is no longer modified.
    boundary_lgas = [f"{state}*{lga}" for state, lga in zip(boundary['statename'], boundary['lganame'])]
    boundary_wards = list(dict.fromkeys(f"{lga}*{ward}" for lga, ward in zip(boundary_lgas, boundary['wardname'])))
    boundary_lgas = list(dict.fromkeys(boundary_lgas))

    lga_keys = [f"{state}*{lga}" for state, lga in zip(dataset[admin.state], dataset[admin.lga])]
    lga_renamer = {lga: compare_admin_data_ii(lga, boundary_lgas) for lga in dict.fromkeys(lga_keys)}
    lga_keys = [lga_renamer[lga] for lga in lga_keys]
    dataset[admin.lga] = [lga.split('*')[-1] for lga in lga_keys]

    # Each ward is matched only against the wards of the LGA it was matched to above (a few dozen names, not the whole
    # state). A ward whose LGA was not found in the boundary is still matched against every ward.
    wards_by_lga: dict[str, list[str]] = {}
    for ward in boundary_wards:
        wards_by_lga.setdefault(ward.rsplit('*', 1)[0], []).append(ward)

    ward_keys = [f"{lga}*{ward}" for lga, ward in zip(lga_keys, dataset[admin.ward])]
    ward_renamer = {
        ward: compare_admin_data_ii(ward, wards_by_lga.get(ward.rsplit('*', 1)[0], boundary_wards), 90)
        for ward in dict.fromkeys(ward_keys)}

    dataset[admin.ward] = [ward_renamer[ward].split('*')[-1] for ward in ward_keys]

    return dataset