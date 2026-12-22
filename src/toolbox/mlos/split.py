import  numpy as np
import pandas as pd

from toolbox.configs import CONFIG
from toolbox.dataops import disaggregate as disaggregate_checks
from toolbox.mlos import get_admin_col, detect_unique_admin_field, MLoSAttributes


def prepare(settlements_data: pd.DataFrame, level):
    # What would stop the split (no state/LGA/ward columns, names that are numbers) is refused here with a
    # message that says what to fix; the rest is carried as warnings in the response (hardening: DataOps).
    report = disaggregate_checks.validate_input(settlements_data, level)
    # The input's own validation rules (drop-downs and the like) go to every new sheet; the preset rules
    # only fill the columns the input has no rule for (all of them for a CSV or a workbook without rules).
    data_copy = settlements_data.copy()
    state, lga, ward = [get_admin_col(settlements_data, col) for col in ['state', 'lga', 'ward']]
    unique_col = detect_unique_admin_field(settlements_data)

    attrs = MLoSAttributes()(data_copy, CONFIG['ATTRIBUTE_COLUMNS'])
    settlements_data.loc[:, ['Comment']] = np.nan
    initial_cols = settlements_data.columns.tolist()

    if level == 'state':
        level_code = state
        title = level.title()
    elif level == 'lga':
        level_code = 'unique_lga_code'
        settlements_data[level_code] = settlements_data[state] + "_" + settlements_data[lga]
        title = level.upper()
    else:
        level_code = 'unique_ward_code'
        settlements_data[level_code] = settlements_data[state] + "_" + settlements_data[lga] + "_" + settlements_data[ward]
        title = level.title()

    data_level_group = settlements_data.groupby(level_code)
    disaggregate_checks.check_groups(report, data_level_group.size(), len(settlements_data), level)

    cols_to_drop = [
        'globalid', 'validation_status', 'master.id',
        'mlos_id', 'source', 'unique_ward_code', 'unique_lga_code',
    ]

    cols_to_drop = [col for col in cols_to_drop if col not in initial_cols]
    return attrs, data_level_group, cols_to_drop, title, report