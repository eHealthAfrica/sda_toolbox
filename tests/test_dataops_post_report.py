"""Tests for the Post Implementation report data checks (toolbox/dataops/post_report.py).

Run from the repo root:  python -m unittest tests.test_dataops_post_report -v
Pandas only (see test_dataops.py): the tool's own fuzzy column finder is replaced by a simple one.
"""
import unittest

import numpy as np
import pandas as pd

from tests import test_dataops  # noqa: F401  (puts the package, and the FastAPI stand-in, on the path)
from toolbox.errors import DataContractError
from toolbox.dataops import post_report as pr
from toolbox.dataops.checks import Report

KNOWN = ['Fully Covered', 'Partially Covered', 'Poorly Covered', 'No Coverage']


def admin_finder(df):
    return {field: next((c for c in df.columns if field in str(c).lower()), None) for field in pr.ADMIN_FIELDS}


FINDERS = {'find_admin_cols': admin_finder, 'known_values': KNOWN}


def settlements(n=12, **over):
    data = {
        'State': ['Kano'] * n,
        'LGA': [f'Lga{i % 3}' for i in range(n)],
        'Ward': [f'Ward{i % 5}' for i in range(n)],
        'Settlement': [f'Settlement{i}' for i in range(n)],
        'Visitation': ['Fully Covered', 'Partially Covered', 'Poorly Covered', 'No Coverage'] * (n // 4),
    }
    data.update(over)
    return pd.DataFrame(data)


def check(data, col='Visitation', **kw):
    return pr.validate_input(data, col, **FINDERS, **kw)


def codes(report):
    return [f.code for f in report.findings]


class Inputs(unittest.TestCase):
    def test_a_good_list_passes_without_findings(self):
        self.assertEqual(check(settlements()).findings, [])

    def test_an_empty_list_is_refused(self):
        with self.assertRaises(DataContractError) as raised:
            check(settlements(0))
        self.assertEqual(raised.exception.code, 'empty_settlements')

    def test_a_missing_report_column_is_refused(self):
        with self.assertRaises(DataContractError) as raised:
            check(settlements(), 'Coverage')
        self.assertIn("'Coverage'", raised.exception.message)

    def test_a_missing_admin_column_is_refused_by_name(self):
        for column, text in (('State', 'state'), ('LGA', 'LGA'), ('Ward', 'ward'), ('Settlement', 'settlement name')):
            with self.assertRaises(DataContractError) as raised:
                check(settlements().drop(columns=column))
            self.assertEqual(raised.exception.code, 'missing_admin_columns')
            self.assertIn(text, raised.exception.message)

    def test_name_columns_of_numbers_are_refused(self):
        with self.assertRaises(DataContractError) as raised:
            check(settlements(Ward=list(range(12))))
        self.assertEqual(raised.exception.code, 'wrong_column_type')
        self.assertIn("'Ward'", raised.exception.message)

    def test_a_name_column_with_nothing_in_it_is_refused(self):
        with self.assertRaises(DataContractError) as raised:
            check(settlements(LGA=[np.nan] * 12))
        self.assertEqual(raised.exception.code, 'wrong_column_type')

    def test_an_underscore_in_a_state_or_lga_name_is_refused(self):
        with self.assertRaises(DataContractError) as raised:
            check(settlements(LGA=['Ab_cd'] * 6 + ['Lga1'] * 6))
        self.assertEqual(raised.exception.code, 'underscore_in_name')
        self.assertIn('Ab_cd', raised.exception.message)

    def test_an_underscore_in_a_ward_is_fine(self):
        self.assertEqual(check(settlements(Ward=['Ward_1'] * 12)).findings, [])

    def test_coverage_values_that_are_not_categories_are_refused_or_warned(self):
        with self.assertRaises(DataContractError):
            check(settlements(Visitation=['Visited', 'Not Visited'] * 6))
        report = check(settlements(Visitation=['Fully Covered'] * 11 + ['Covered fully']))
        self.assertEqual(codes(report), ['unknown_coverage_values'])
        self.assertFalse(report.findings[0].fatal)

    def test_blank_names_are_warned_about(self):
        report = check(settlements(State=['Kano'] * 11 + [None], LGA=['Lga1'] * 10 + [None, ' '],
                                   Ward=['W'] * 9 + [None] * 3))
        self.assertEqual(sorted(codes(report)), ['blank_lga', 'blank_state', 'blank_ward'])
        self.assertTrue(all(not f.fatal for f in report.findings))

    def test_warnings_travel_in_the_header(self):
        report = check(settlements(Ward=['W'] * 11 + [None]))
        self.assertIn('blank_ward', report.headers()['X-Data-Warning'])


class Output(unittest.TestCase):
    def test_no_charts_is_reported(self):
        self.assertIn('no_charts', codes(pr.check_output(Report(pr.TOOL), [])))

    def test_the_expected_number_of_charts_is_fine(self):
        self.assertEqual(pr.check_output(Report(pr.TOOL), [object()] * 6, 3).findings, [])

    def test_missing_charts_are_reported(self):
        self.assertIn('charts_missing', codes(pr.check_output(Report(pr.TOOL), [object()] * 4, 3)))

    def test_count_lgas_counts_state_lga_pairs(self):
        data = settlements(State=['Kano'] * 6 + ['Kaduna'] * 6, LGA=['A', 'B', 'A', 'B', 'A', 'B'] * 2)
        self.assertEqual(pr.count_lgas(data, find_admin_cols=admin_finder), 4)


if __name__ == '__main__':
    unittest.main()
