"""Tests for the MLoS fixer data checks (toolbox/dataops/mlos_fixer.py).

Run from the repo root:  python -m unittest tests.test_dataops_mlos_fixer -v
"""
import unittest

import numpy as np
import pandas as pd

from tests import test_dataops  # noqa: F401
from toolbox.errors import DataContractError
from toolbox.dataops import mlos_fixer as mf


def ward_finder(df):
    return next((c for c in df.columns if 'ward' in str(c).lower()), None)


def column_finder(df, name):
    return next((c for c in df.columns if str(c).lower() == name), None)


FINDERS = {'find_ward_column': ward_finder, 'find_column': column_finder}


def mlos(n=6, **over):
    data = {'ward': ['A', 'A', 'B', 'B', 'C', 'C'][:n], 'take_off_point': ['PHC1', None, 'PHC2', 'PHC3', None, None][:n],
            'latitude': np.linspace(12.0, 12.1, n), 'longitude': np.linspace(8.0, 8.1, n),
            'eha_guid': [f'g{i}' for i in range(n)]}
    data.update(over)
    return pd.DataFrame(data)


def check(data, **kw):
    return mf.validate_input(data, **FINDERS, **kw)


def codes(report):
    return [f.code for f in report.findings]


class Inputs(unittest.TestCase):
    def refused(self, data, **kw):
        with self.assertRaises(DataContractError) as raised:
            check(data, **kw)
        return raised.exception

    def test_empty_file_refused(self):
        self.refused(mlos(0), set_global_id=True)

    def test_nothing_selected_is_a_warning(self):
        self.assertEqual(codes(check(mlos())), ['no_fix_selected'])

    def test_global_id_alone_needs_nothing_else(self):
        self.assertEqual(check(pd.DataFrame({'x': [1]}), set_global_id=True).findings, [])

    def test_shift_needs_latitude_and_longitude_by_name(self):
        error = self.refused(mlos().rename(columns={'latitude': 'lat'}), shift_points=True)
        self.assertIn("'latitude'", error.message)

    def test_shift_refuses_text_coordinates(self):
        data = mlos()
        data['latitude'] = data['latitude'].astype(object)
        data.loc[2, 'latitude'] = '12N'
        self.assertIn('not a number', self.refused(data, shift_points=True).message)

    def test_shift_refuses_when_no_record_has_a_location(self):
        data = mlos(latitude=np.nan, longitude=np.nan)
        self.assertIn('nothing to shift', self.refused(data, shift_points=True).message)

    def test_blank_locations_alongside_good_ones_are_fine(self):
        data = mlos()
        data.loc[1, ['latitude', 'longitude']] = np.nan
        self.assertEqual(check(data, shift_points=True).findings, [])

    def test_impossible_locations_warn(self):
        data = mlos()
        data.loc[0, ['latitude', 'longitude']] = 0
        data.loc[1, 'latitude'] = 120
        report = check(data, shift_points=True)
        self.assertEqual(codes(report), ['impossible_coordinates'])
        self.assertEqual(report.findings[0].details['rows'], 2)

    def test_takeoff_needs_ward_and_takeoff_columns(self):
        self.assertIn('no_ward_column', str(self.refused(mlos().drop(columns='ward'), populate_takeoff=True).details))
        self.assertIn('no_takeoff_column',
                      str(self.refused(mlos().drop(columns='take_off_point'), populate_takeoff=True).details))

    def test_wards_that_cannot_be_filled_are_counted(self):
        report = check(mlos(), populate_takeoff=True)
        self.assertEqual(codes(report), ['takeoff_not_fillable'])
        self.assertEqual((report.findings[0].details['wards_without'], report.findings[0].details['wards_with_several']),
                         (1, 1))


class Outputs(unittest.TestCase):
    def report(self):
        return check(mlos(), set_global_id=True)

    def test_same_rows_pass(self):
        self.assertEqual(mf.check_output(self.report(), mlos(), 6, set_global_id=True, guid_column='eha_guid').findings, [])

    def test_row_changes_flagged(self):
        self.assertEqual(codes(mf.check_output(self.report(), mlos(4), 6)), ['rows_lost'])

    def test_ids_still_missing_or_repeated_flagged_only_when_asked(self):
        data = mlos()
        data.loc[0, 'eha_guid'] = None
        data.loc[2, 'eha_guid'] = 'g1'
        report = mf.check_output(self.report(), data, 6, set_global_id=True, guid_column='eha_guid')
        self.assertEqual(codes(report), ['global_ids_not_fixed'])
        self.assertEqual(mf.check_output(self.report(), data, 6, set_global_id=False, guid_column='eha_guid').findings, [])


if __name__ == '__main__':
    unittest.main()
