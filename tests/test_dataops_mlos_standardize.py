"""Tests for the MLoS standardizer data checks (toolbox/dataops/mlos_standardize.py).

Run from the repo root:  python -m unittest tests.test_dataops_mlos_standardize -v
Pandas only (see test_dataops.py): the tool's own attribute finder is replaced by a simple one.
"""
import unittest

import pandas as pd

from tests import test_dataops  # noqa: F401  (puts the package, and the FastAPI stand-in, on the path)
from toolbox.errors import DataContractError
from toolbox.dataops import mlos_standardize as ms


def finder(df):
    return {'y_n_attributes': {c: c for c in df.columns if str(c).lower() in ('urban', 'rural')},
            'numeric_attributes': {}, 'preset_attributes': {}}


def takeoff(df):
    return 'take_off_point' if 'take_off_point' in df.columns else None


def mlos(n=5):
    return pd.DataFrame({'state': ['Kano'] * n, 'urban': ['Y'] * n, 'eha_guid': [f'id{i}' for i in range(n)],
                         'take_off_point': ['Duma PHC'] * n})


def codes(report):
    return [f.code for f in report.findings]


class Inputs(unittest.TestCase):
    def test_a_good_file_passes(self):
        self.assertEqual(ms.validate_input(mlos(), find_attribute_columns=finder, find_take_off_column=takeoff).findings, [])

    def test_an_empty_file_is_refused(self):
        with self.assertRaises(DataContractError) as raised:
            ms.validate_input(mlos(0), find_attribute_columns=finder, find_take_off_column=takeoff)
        self.assertIn('empty_mlos', str(raised.exception.code))

    def test_a_repeated_header_is_refused_and_named(self):
        data = pd.DataFrame([[1, 2, 3]], columns=['state', 'urban', 'urban'])
        with self.assertRaises(DataContractError) as raised:
            ms.validate_input(data, find_attribute_columns=finder, find_take_off_column=takeoff)
        self.assertIn('urban', raised.exception.message)

    def test_a_file_with_no_take_off_point_column_is_refused_with_what_to_do(self):
        with self.assertRaises(DataContractError) as raised:
            ms.validate_input(mlos().drop(columns='take_off_point'), find_attribute_columns=finder,
                              find_take_off_column=takeoff)
        self.assertEqual(raised.exception.code, 'no_take_off_point_column')
        self.assertIn('take_off_point', raised.exception.message)

    def test_a_take_off_lookup_that_fails_or_cannot_run_does_not_block_the_run(self):
        def boom(df):
            raise RuntimeError('x')

        def missing(df):
            raise ImportError('x')
        for lookup in (boom, missing):
            data = mlos().drop(columns='take_off_point')
            self.assertEqual(ms.validate_input(data, find_attribute_columns=finder, find_take_off_column=lookup).findings, [])

    def test_no_attribute_columns_is_a_warning(self):
        report = ms.validate_input(pd.DataFrame({'state': ['Kano'], 'take_off_point': ['x'], 'x': [1]}), find_attribute_columns=finder, find_take_off_column=takeoff)
        self.assertEqual(codes(report), ['no_attribute_columns'])
        self.assertFalse(report.findings[0].fatal)

    def test_a_finder_that_fails_is_a_warning_and_a_missing_library_is_silent(self):
        def boom(df):
            raise RuntimeError('x')

        def missing(df):
            raise ImportError('x')
        self.assertEqual(codes(ms.validate_input(mlos(), find_attribute_columns=boom, find_take_off_column=takeoff)), ['no_attribute_columns'])
        self.assertEqual(ms.validate_input(mlos(), find_attribute_columns=missing, find_take_off_column=takeoff).findings, [])


class Outputs(unittest.TestCase):
    def report(self):
        return ms.validate_input(mlos(), find_attribute_columns=finder, find_take_off_column=takeoff)

    def test_same_rows_and_unique_ids_pass(self):
        self.assertEqual(ms.check_output(self.report(), mlos(), 5, guid_column='eha_guid').findings, [])

    def test_lost_and_gained_rows_are_flagged(self):
        self.assertEqual(codes(ms.check_output(self.report(), mlos(3), 5)), ['rows_lost'])
        self.assertEqual(codes(ms.check_output(self.report(), mlos(7), 5)), ['rows_gained'])

    def test_repeated_global_ids_are_flagged(self):
        data = mlos()
        data['eha_guid'] = 'same'
        report = ms.check_output(self.report(), data, 5, guid_column='eha_guid')
        self.assertEqual(codes(report), ['duplicate_global_ids'])
        self.assertIn('4', report.findings[0].message)

    def test_missing_guid_column_is_ignored(self):
        self.assertEqual(ms.check_output(self.report(), mlos(), 5, guid_column='nope').findings, [])


if __name__ == '__main__':
    unittest.main()
