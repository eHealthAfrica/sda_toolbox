"""Tests for the DIP generator/validator data checks (toolbox/dataops/dip_plan.py).

Run from the repo root:  python -m unittest tests.test_dataops_dip_plan -v
"""
import unittest

import pandas as pd

from tests import test_dataops  # noqa: F401
from toolbox.errors import DataContractError
from toolbox.dataops import dip_plan as dp


def admin_finder(df):
    names = {'state': 'State', 'lga': 'LGA', 'ward': 'Ward', 'settlement': 'Settlement'}
    return {f: (names[f] if names[f] in df.columns else None) for f in dp.ADMIN_FIELDS}


def team_finder(df):
    return next((c for c in df.columns if 'team' in str(c).lower() and 'h2h' not in str(c).lower()), None)


def day_finder(df):
    return next((c for c in df.columns if 'day' in str(c).lower()), None)


FINDERS = dict(find_admin_cols=admin_finder, find_team_col=team_finder, find_day_col=day_finder)


def dip(n=6, **over):
    data = {'State': ['Kano'] * n, 'LGA': ['Dala'] * 3 + ['Gwale'] * (n - 3),
            'Ward': ['W1'] * 3 + ['W2'] * (n - 3), 'Settlement': [f'S{i}' for i in range(n)],
            'Team Code': ['1', '2', '3', '4', '5', '6'][:n], 'Days': ['Day 1, 2'] * n}
    data.update(over)
    return pd.DataFrame(data)


def allocation(**over):
    data = {'LGA': ['Dala', 'Gwale'], 'Ward': ['W1', 'W2'], 'H2H Teams': [3, 3]}
    data.update(over)
    return pd.DataFrame(data)


def check(d=None, a=None, **kw):
    return dp.validate_input(dip() if d is None else d, a, **FINDERS, **kw)


def codes(report):
    return [f.code for f in report.findings]


class TheDip(unittest.TestCase):
    def refused(self, d=None, a=None, **kw):
        with self.assertRaises(DataContractError) as raised:
            check(d, a, **kw)
        return raised.exception

    def test_a_good_dip_passes(self):
        self.assertEqual(check().findings, [])

    def test_an_empty_dip_is_refused(self):
        self.assertEqual(self.refused(dip().iloc[0:0]).code, 'empty_dip')

    def test_missing_admin_columns_are_named(self):
        error = self.refused(dip().drop(columns=['Ward', 'Settlement']))
        self.assertIn('ward', error.message)
        self.assertIn('settlement name', error.message)

    def test_missing_team_and_day_columns_are_each_reported(self):
        error = self.refused(dip().drop(columns=['Team Code', 'Days']))
        self.assertIn('no_team_column', str(error.details))
        self.assertIn('no_day_column', str(error.details))

    def test_team_codes_above_ten_thousand_are_refused_even_as_numbers(self):
        error = self.refused(dip(**{'Team Code': [1, 2, 3, 4, 12345, 6]}))
        self.assertEqual(error.code, 'team_codes_too_large')
        self.assertIn('12345', error.message)

    def test_days_without_team_and_team_without_days_warn(self):
        d = dip(**{'Team Code': [None, '2', '3', '4', '5', '6'], 'Days': ['Day 1'] * 5 + [None]})
        self.assertEqual(sorted(codes(check(d))), ['days_without_team', 'team_without_days'])


class TheAllocation(unittest.TestCase):
    def refused(self, a, need=True):
        with self.assertRaises(DataContractError) as raised:
            check(None, a, need_allocation=need)
        return raised.exception

    def test_a_good_allocation_passes(self):
        self.assertEqual(check(None, allocation(), need_allocation=True).findings, [])

    def test_not_needed_means_not_looked_at(self):
        self.assertEqual(check(None, None, need_allocation=False).findings, [])

    def test_the_validator_without_an_allocation_is_refused(self):
        self.assertEqual(self.refused(None).code, 'no_team_allocation')

    def test_empty_allocation_refused(self):
        self.assertEqual(self.refused(allocation().iloc[0:0]).code, 'empty_team_allocation')

    def test_no_h2h_column_refused(self):
        self.assertEqual(self.refused(allocation().drop(columns='H2H Teams')).code, 'no_h2h_teams')

    def test_text_in_h2h_teams_refused(self):
        self.assertEqual(self.refused(allocation(**{'H2H Teams': [3, 'many']})).code, 'h2h_teams_not_numbers')

    def test_missing_allocation_lga_or_ward_column_refused(self):
        self.assertEqual(self.refused(allocation().rename(columns={'Ward': 'x'})).code, 'allocation_admin_columns')

    def test_wards_missing_from_the_allocation_are_named(self):
        report = check(None, allocation(Ward=['W1', 'Other']), need_allocation=True)
        self.assertEqual(codes(report), ['wards_not_allocated'])
        self.assertIn('GwaleW2', report.findings[0].message)

    def test_a_ward_listed_twice_warns(self):
        a = pd.concat([allocation(), allocation().iloc[:1]], ignore_index=True)
        self.assertEqual(codes(check(None, a, need_allocation=True)), ['wards_repeated_in_allocation'])


class TheGeneratorOutput(unittest.TestCase):
    def test_one_pdf_per_team_passes_and_otherwise_warns(self):
        prepared = pd.DataFrame({'unique_team_code': ['a_1', 'a_2', 'a_2']})
        self.assertEqual(dp.check_generator_output(check(), {'dip': prepared}, ['x', 'y']).findings, [])
        self.assertEqual(codes(dp.check_generator_output(check(), {'dip': prepared}, ['x'])), ['team_pdf_count'])


if __name__ == '__main__':
    unittest.main()
