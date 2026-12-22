import re
from dataclasses import dataclass

import pandas as pd

from toolbox.dataops.dip_standardize import entry_text, qc_issues, split_team_codes, standardize_day_entry
from toolbox.exceptions import DataError
from toolbox.mlos import get_admin_col
from toolbox.tools import find_column
from toolbox.utils import timer


@dataclass
class TemplateFields:
    state: str
    lga: str
    ward: str
    settlement: str
    takeoff: str
    category: str
    target_pop: str
    households: str
    team: str
    activity_days: str



def greater_than_10k(text: str):
    try:
        int_text = int(text)
        if int_text > 10000:
            return "Review"
        return None
    except (TypeError, ValueError):
        return None


def clean_team_code(value):
    if value is None:
        return None
    if isinstance(value, int):
        return str(int(value)).replace('.0','')
    # Ensure it's a string, then replace any of the 4 chars with ;
    return re.sub(r'[&,_/-]', ';', str(value))


def clean_activity_days(value: str):
    if pd.isna(value):
        return None

    values = re.sub(r"Day ", "", value, re.IGNORECASE).strip()
    days = re.findall(r'\d', values)
    valid_days = [day for day in days if int(day) < 5]
    unique_days = set(map(int, valid_days))
    days_str = f"Day {', '.join(map(str, unique_days))}"
    return days_str


def split_record_to_rows(dataset: pd.DataFrame, record_col: str, team_delimiter: str=";") -> pd.DataFrame:
    dataset[record_col] = dataset[record_col].str.split(team_delimiter)
    exploded_dip = dataset.explode(record_col)
    exploded_dip[record_col] = exploded_dip[record_col].str.strip()
    return exploded_dip


def validate_team_codes(dataset: pd.DataFrame, team_code_col: str) -> pd.DataFrame:
    dataset['Team Code Review'] = dataset[team_code_col].apply(greater_than_10k)
    flagged_team_data = dataset.loc[dataset['Team Code Review'] == 'Review']
    if not flagged_team_data.empty:
        flagged_team_codes = flagged_team_data[team_code_col].unique().tolist()
        raise DataError(
            'Invalid Team Codes',
            f"The Following Team Codes are invalid {'\n'.join(flagged_team_codes)}"
        )

    dataset[team_code_col] = dataset[team_code_col].apply(clean_team_code)
    dataset.drop(columns=["Team Code Review"], inplace=True)
    return dataset


def find_day_of_activity_col(dataset: pd.DataFrame):
    cols = dataset.columns.tolist()
    searches = [re.search(r"^.*?\bDay\b.*$", col, re.IGNORECASE) for col in cols]
    if all(search is None for search in searches):
        raise DataError("Not Found", "No Column Matches Day of Activity")

    #Todo: Try an Approach that looks the text day in the string columns

    activity_day_col = [search.group(0) for search in searches if search is not None][0]
    return activity_day_col


def standardize_activity_days(dataset: pd.DataFrame, day_col: str=None) -> pd.DataFrame:
    activity_day_col = day_col if day_col else find_day_of_activity_col(dataset)
    dataset[activity_day_col] = dataset[activity_day_col].apply(clean_activity_days)
    return dataset


def prepare_dip_data(dataset: pd.DataFrame) -> tuple[pd.DataFrame, TemplateFields]:
    print("Finding Necessary Attribute Columns")
    state, lga, ward, settlement = [get_admin_col(dataset, admin) for admin in ['state', 'lga', 'ward', 'settlement']]
    team_col = find_column(dataset, 'Team')
    days_col = find_day_of_activity_col(dataset)
    dataset = dataset.loc[
        (dataset[days_col].notna()) |
        (dataset[team_col].notna())
        ]

    # dataset = validate_team_codes(dataset, team_col)
    # dataset = split_record_to_rows(dataset, team_col)
    dataset[team_col] = dataset[team_col].astype('string')
    dataset[team_col] = dataset[team_col].str.pad(3, 'left', '0')
    dataset['unique_team_code'] = dataset.apply(
        lambda row: f"{row[state]}_{row[lga]}_{row[ward]}_{row[team_col]}", axis=1)

    # dataset = standardize_activity_days(dataset, days_col)
    take_off_col = find_column(dataset, 'Take off', 'ignore')
    households = find_column(dataset, 'households', 'ignore')
    category_col = find_column(dataset, 'category', 'ignore')
    tp = find_column(dataset, 'target_population', 'ignore')

    fields: TemplateFields = TemplateFields(
        state=state,
        lga=lga,
        ward=ward,
        settlement=settlement,
        takeoff=take_off_col,
        category=category_col,
        target_pop=tp,
        households=households,
        team=team_col,
        activity_days=days_col
    )

    return dataset, fields


def define_team_ranges(distribution_data: pd.DataFrame) -> pd.DataFrame:
    distribution_data.sort_values(by='Admin Code', inplace=True)
    distribution_data['Highest Team Code'] = distribution_data['H2H Teams'].cumsum()
    distribution_data['Lowest Team Code'] = distribution_data['Highest Team Code'] - distribution_data['H2H Teams'] + 1
    distribution_data['Team Allocation Range'] = distribution_data.apply(
        lambda row: f"{row['Lowest Team Code']} - {row['Highest Team Code']}", axis=1)

    return distribution_data


def line_list_issues(dataset: pd.DataFrame, review_column: str, fields: TemplateFields) -> str:
    issues_data = dataset.loc[dataset[review_column].notna()]
    issues_data["Msg"] = issues_data.apply(
        lambda row: f"Issues Encountered in {row[fields.ward]} ward, {row[fields.lga]} LGA issues {row[review_column]}",
        axis=1)

    issues_log = issues_data['Msg'].tolist()
    return "\n".join(issues_log)


@dataclass
class StandardizedDip:
    data: pd.DataFrame      # the standardized rows
    review: pd.DataFrame    # the rows that broke a rule, as uploaded, with what to check
    day_col: str
    team_col: str
    lga: str | None
    ward: str | None


@timer(display=True)
def standardize_dip(
        dataset: pd.DataFrame, day_col: str = None, team_col: str = None, split_teams: bool = True) -> StandardizedDip:
    """Standardize the activity day and team code columns of a DIP.

    The activity day becomes "Day 1, 3" (every digit written, once each, in order) and the team code a three-digit code
    ("12/13" -> "012" and "013"; a six-digit "123587" -> "123" and "587"). An "H2H" prefix is dropped ("H2H12" -> "012",
    house-to-house teams being the norm); "SP" (Special Team) and "FP" (Fixed Post) are kept ("SP03" -> "SP003"). With `split_teams` a settlement that lists
    several teams gets a row for each of them, as the validator expects; without it the codes stay in one cell, joined
    by ";". A `unique_team_code` column (LGA_Ward_Team) is added when the LGA and Ward columns are found.

    Nothing a row holds stops the run. A row that breaks a rule (see toolbox.dataops.dip_standardize.qc_issues: a team
    code that cannot be split, a day with no day number, a missing team or day, ...) is standardized as far as it
    can be, with what cannot be read kept as written, and is also listed in `review` exactly as uploaded, with what to
    check. Rows with neither a day nor a team are left out of `data` and appear in `review` only.

    `day_col` and `team_col` are the columns to use; when one is not given it is looked up as prepare_dip_data does.
    """
    source = dataset.reset_index(drop=True)
    day_col = day_col or find_day_of_activity_col(source)
    team_col = team_col or find_column(source, 'Team')
    lga, ward = (get_admin_col(source, admin, 'ignore') for admin in ('lga', 'ward'))

    days = source[day_col].map(entry_text)
    teams = source[team_col].map(entry_text)
    review = _review_rows(source, days, teams, day_col, team_col)

    dip = source.loc[days.notna() | teams.notna()].copy()
    dip[day_col] = dip[day_col].map(standardize_day_entry)
    codes = dip[team_col].map(split_team_codes)
    if split_teams:
        dip[team_col] = codes.map(lambda parts: parts or [None])
        dip = dip.explode(team_col, ignore_index=True)
    else:
        dip[team_col] = codes.map(lambda parts: ';'.join(parts) if parts else None)
        dip = dip.reset_index(drop=True)

    if lga and ward:
        dip['unique_team_code'] = [
            f"{lga_name}_{ward_name}_{team}" if isinstance(team, str) else None
            for lga_name, ward_name, team in zip(dip[lga], dip[ward], dip[team_col])]

    return StandardizedDip(dip, review, day_col, team_col, lga, ward)


def _review_rows(source: pd.DataFrame, days: pd.Series, teams: pd.Series, day_col: str, team_col: str) -> pd.DataFrame:
    """The rows of the upload that broke a rule, untouched, with the row number in the upload, what is wrong, and what
    the day and team code became. The same columns whether or not there are any rows."""
    issues = [qc_issues(day, team) for day, team in zip(days, teams)]
    flagged = [i for i, found in enumerate(issues) if found]

    review = source.iloc[flagged].copy()
    review[f'{day_col} (standardized)'] = days.iloc[flagged].map(standardize_day_entry)
    review[f'{team_col} (standardized)'] = teams.iloc[flagged].map(lambda team: ';'.join(split_team_codes(team)) or None)
    review.insert(0, 'QC Code', [';'.join(code for code, _text in issues[i]) for i in flagged], allow_duplicates=True)
    review.insert(0, 'QC Issue', [' '.join(text for _code, text in issues[i]) for i in flagged], allow_duplicates=True)
    review.insert(0, 'Source Row', [i + 2 for i in flagged], allow_duplicates=True)     # row 1 of the upload is the header
    return review.reset_index(drop=True)
