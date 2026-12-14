"""Tests for the MLoS update-validation data checks (toolbox/dataops/mlos_update.py).

Run from the repo root:  python -m unittest tests.test_dataops_mlos_update -v
"""
import types
import unittest

import numpy as np
import pandas as pd

from tests import test_dataops  # noqa: F401
from toolbox.errors import DataContractError
from toolbox.dataops import mlos_update as mu


def admin_finder(df):
    return {f: next((c for c in df.columns if f in str(c).lower()), None) for f in mu.ADMIN_FIELDS}


def geom_finder(df):
    return types.SimpleNamespace(latitude='latitude' if 'latitude' in df.columns else None,
                                 longitude='longitude' if 'longitude' in df.columns else None)


def unique_finder(df):
    return 'unique_code' if 'unique_code' in df.columns else None


def column_finder(df, name):
    return next((c for c in df.columns if str(c).lower() == name), None)


FINDERS = dict(find_admin_cols=admin_finder, find_geom_cols=geom_finder, find_unique=unique_finder,
               find_column=column_finder)


def mlos(n=10, **over):
    data = {'state': ['Kano'] * n, 'lga': ['L'] * n, 'ward': ['W'] * n, 'settlement': [f's{i}' for i in range(n)],
            'latitude': np.linspace(12, 12.1, n), 'longitude': np.linspace(8, 8.1, n),
            'unique_code': [f'c{i}' for i in range(n)]}
    data.update(over)
    return pd.DataFrame(data)


def validation(n=10, **over):
    data = {'state': ['Kano'] * n, 'lga': ['L'] * n, 'ward': ['W'] * n, 'settlement': [f's{i}' for i in range(n)],
            'population': [100] * n, 'settlement_category': ['urban'] * n, 'unique_code': [f'c{i}' for i in range(n)]}
    data.update(over)
    return pd.DataFrame(data)


def check(m=None, v=None):
    return mu.validate_input(mlos() if m is None else m, validation() if v is None else v, **FINDERS)


def codes(report):
    return [f.code for f in report.findings]


class Inputs(unittest.TestCase):
    def refused(self, m=None, v=None):
        with self.assertRaises(DataContractError) as raised:
            check(m, v)
        return raised.exception

    def test_good_files_pass(self):
        self.assertEqual(check().findings, [])

    def test_empty_files_refused(self):
        self.assertEqual(self.refused(m=mlos(0)).code, 'empty_mlos')
        self.assertEqual(self.refused(v=validation(0)).code, 'empty_validation')

    def test_missing_admin_columns_name_the_file(self):
        self.assertIn('MLoS', self.refused(m=mlos().drop(columns='ward')).message)
        error = self.refused(v=validation().drop(columns='lga'))
        self.assertIn('validation data', error.message)
        self.assertIn('LGA', error.message)

    def test_mlos_needs_coordinates(self):
        self.assertEqual(self.refused(m=mlos().drop(columns='longitude')).code, 'no_coordinate_columns')

    def test_validation_needs_population_and_a_category(self):
        self.assertEqual(self.refused(v=validation().drop(columns='population')).code, 'no_population_column')
        self.assertEqual(self.refused(v=validation().drop(columns='settlement_category')).code, 'no_settlement_category')

    def test_urban_rural_scattered_columns_stand_in_for_the_category(self):
        v = validation().drop(columns='settlement_category')
        for c in ('urban', 'rural', 'scattered'):
            v[c] = 'y'
        self.assertEqual(check(v=v).findings, [])

    def test_more_than_one_state_refused_and_listed(self):
        v = validation(state=['Kano'] * 5 + ['Kaduna'] * 5)
        error = self.refused(v=v)
        self.assertIn('Kaduna', error.message)
        self.assertIn('Kano', error.message)

    def test_validation_with_no_state_names_refused(self):
        self.assertEqual(self.refused(v=validation(state=[None] * 10)).code, 'validation_states')

    def test_other_state_warns(self):
        self.assertEqual(codes(check(v=validation(state=['Kaduna'] * 10))), ['state_not_in_mlos'])

    def test_no_shared_code_warns(self):
        v = validation(unique_code=[f'z{i}' for i in range(10)])
        self.assertEqual(codes(check(v=v)), ['no_matching_codes'])

    def test_few_shared_codes_warn(self):
        v = validation(unique_code=['c0'] + [f'z{i}' for i in range(9)])
        self.assertEqual(codes(check(v=v)), ['few_matching_codes'])

    def test_repeated_codes_warn_for_each_file(self):
        v = validation(unique_code=['c0'] * 5 + [f'c{i}' for i in range(5, 10)])
        m = mlos(unique_code=['c9'] * 2 + [f'c{i}' for i in range(2, 10)])
        self.assertEqual(sorted(codes(check(m, v))), ['duplicate_codes_mlos', 'duplicate_codes_validation'])

    def test_files_without_codes_skip_the_match_check(self):
        self.assertEqual(check(mlos().drop(columns='unique_code'), validation().drop(columns='unique_code')).findings, [])


class Outputs(unittest.TestCase):
    def test_rows_must_match_the_mlos(self):
        self.assertEqual(mu.check_output(check(), mlos(), 10).findings, [])
        self.assertEqual(codes(mu.check_output(check(), mlos(14), 10)), ['rows_gained'])
        self.assertEqual(codes(mu.check_output(check(), mlos(8), 10)), ['rows_lost'])


if __name__ == '__main__':
    unittest.main()
