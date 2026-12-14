"""Tests for the submission reviewer data checks (toolbox/dataops/submission_reviewer.py).

Run from the repo root:  python -m unittest tests.test_dataops_submission_reviewer -v
Pandas only (see test_dataops.py): the tool's own fuzzy column finders are replaced by simple ones.
"""
import types
import unittest

import numpy as np
import pandas as pd

from tests import test_dataops  # noqa: F401  (puts the package, and the FastAPI stand-in, on the path)
from toolbox.errors import DataContractError
from toolbox.dataops import submission_reviewer as sr
from toolbox.dataops.checks import Report


def admin_finder(df):
    return {field: next((c for c in df.columns if field in str(c).lower()), None) for field in sr.ADMIN_FIELDS}


def geom_finder(df):
    lat = next((c for c in df.columns if 'lat' in str(c).lower()), None)
    lon = next((c for c in df.columns if 'lon' in str(c).lower()), None)
    return types.SimpleNamespace(latitude=lat, longitude=lon)


FINDERS = {'find_admin_cols': admin_finder, 'find_geom_cols': geom_finder}


def submissions(n=20, **over):
    data = {
        'State': ['Kano'] * n, 'LGA': [f'Lga{i % 3}' for i in range(n)], 'Ward': [f'Ward{i % 5}' for i in range(n)],
        'Settlement': [f'S{i}' for i in range(n)],
        'Latitude': np.linspace(12.0, 12.1, n), 'Longitude': np.linspace(8.0, 8.1, n),
    }
    data.update(over)
    return pd.DataFrame(data)


def check(data, state=None):
    return sr.validate_input(data, state, **FINDERS)


def codes(report):
    return [f.code for f in report.findings]


class Inputs(unittest.TestCase):
    def refused(self, data, state=None):
        with self.assertRaises(DataContractError) as raised:
            check(data, state)
        return raised.exception

    def test_a_good_file_passes_without_findings(self):
        self.assertEqual(check(submissions()).findings, [])
        self.assertEqual(check(submissions(), 'Kano').findings, [])
        self.assertEqual(check(submissions(), ' kano ').findings, [])

    def test_an_empty_file_is_refused(self):
        self.assertEqual(self.refused(submissions(0)).code, 'empty_submissions')

    def test_a_missing_admin_column_is_refused_by_name(self):
        for column, text in (('State', 'state'), ('LGA', 'LGA'), ('Ward', 'ward'), ('Settlement', 'settlement name')):
            error = self.refused(submissions().drop(columns=column))
            self.assertEqual(error.code, 'missing_admin_columns')
            self.assertIn(text, error.message)

    def test_name_columns_of_numbers_are_refused(self):
        error = self.refused(submissions(Ward=list(range(20))))
        self.assertEqual(error.code, 'wrong_column_type')
        self.assertIn("'Ward'", error.message)

    def test_missing_coordinates_are_refused(self):
        self.assertEqual(self.refused(submissions().drop(columns=['Latitude', 'Longitude'])).code, 'no_coordinate_columns')

    def test_a_state_with_no_submissions_is_refused_with_the_states_the_file_has(self):
        error = self.refused(submissions(), 'Kaduna')
        self.assertEqual(error.code, 'state_not_in_file')
        self.assertIn('Kano', error.message)

    def test_no_usable_location_is_refused(self):
        self.assertEqual(self.refused(submissions(Latitude=[0.0] * 20, Longitude=[0.0] * 20)).code, 'no_usable_locations')

    def test_some_unusable_locations_are_warned_about(self):
        lat = [12.0] * 15 + [np.nan, 95.0, 0.0, 12.0, 12.0]
        lon = [8.0] * 15 + [8.0, 8.0, 0.0, np.nan, 8.0]
        report = check(submissions(Latitude=lat, Longitude=lon))
        self.assertEqual(codes(report), ['unusable_locations'])
        self.assertFalse(report.findings[0].fatal)

    def test_locations_are_judged_only_among_the_chosen_states_submissions(self):
        # all the bad locations are in Kaduna, which is not being reviewed
        data = submissions(State=['Kano'] * 10 + ['Kaduna'] * 10, Latitude=[12.0] * 10 + [np.nan] * 10)
        self.assertEqual(check(data, 'Kano').findings, [])


class Output(unittest.TestCase):
    def test_most_submissions_failing_is_reported(self):
        report = sr.check_output(Report(sr.TOOL), 100, 20)
        self.assertEqual(codes(report), ['most_failed_review'])

    def test_a_normal_pass_rate_is_fine(self):
        self.assertEqual(sr.check_output(Report(sr.TOOL), 100, 80).findings, [])
        self.assertEqual(sr.check_output(Report(sr.TOOL), 0, 0).findings, [])

    def test_count_in_state(self):
        data = submissions(State=['Kano'] * 12 + ['Kaduna'] * 8)
        self.assertEqual(sr.count_in_state(data, 'kano', find_admin_cols=admin_finder), 12)
        self.assertEqual(sr.count_in_state(data, None, find_admin_cols=admin_finder), 20)


if __name__ == '__main__':
    unittest.main()
