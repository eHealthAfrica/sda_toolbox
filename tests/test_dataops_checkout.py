"""Tests for the checkout update data checks (toolbox/dataops/checkout.py).

Run from the repo root:  python -m unittest tests.test_dataops_checkout -v
Pandas only (see test_dataops.py).
"""
import unittest

import pandas as pd

from tests import test_dataops  # noqa: F401  (puts the package, and the FastAPI stand-in, on the path)
from toolbox.errors import DataContractError
from toolbox.dataops import checkout as co


def mlos(n=10, **over):
    data = {'state_name': ['Kano'] * n, 'lga_name': ['L'] * n, 'ward_name': ['W'] * n,
            'eha_guid': [f'g{i}' for i in range(n)]}
    data.update(over)
    return pd.DataFrame(data)


def db(ids):
    return pd.DataFrame({'eha_guid': ids})


def codes(report):
    return [f.code for f in report.findings]


class TheMlos(unittest.TestCase):
    def refused(self, data):
        with self.assertRaises(DataContractError) as raised:
            co.validate_mlos(data)
        return raised.exception

    def test_a_good_mlos_passes(self):
        self.assertEqual(co.validate_mlos(mlos()).findings, [])

    def test_an_empty_mlos_is_refused_because_it_would_empty_the_checkout(self):
        error = self.refused(mlos(0))
        self.assertEqual(error.code, 'empty_mlos')
        self.assertIn('delete every', error.message)

    def test_missing_admin_columns_are_named(self):
        error = self.refused(mlos().drop(columns=['lga_name', 'ward_name']))
        self.assertIn("'lga_name'", error.message)
        self.assertIn("'ward_name'", error.message)

    def test_a_missing_guid_column_is_refused(self):
        self.assertEqual(self.refused(mlos().drop(columns='eha_guid')).code, 'no_guid_column')

    def test_blank_guids_are_refused_and_counted(self):
        error = self.refused(mlos(eha_guid=[None, '', ' '] + [f'g{i}' for i in range(7)]))
        self.assertEqual(error.code, 'blank_guids')
        self.assertIn('3', error.message)

    def test_repeated_guids_warn(self):
        report = co.validate_mlos(mlos(eha_guid=['g0'] * 3 + [f'g{i}' for i in range(1, 8)]))
        self.assertEqual(codes(report), ['duplicate_guids'])
        self.assertEqual(report.findings[0].details['rows'], 2)


class AgainstTheCheckout(unittest.TestCase):
    def compare(self, checkout_ids, m=None):
        m = mlos() if m is None else m
        return co.compare_with_checkout(co.validate_mlos(m), m, db(checkout_ids))

    def test_a_matching_checkout_passes(self):
        self.assertEqual(self.compare([f'g{i}' for i in range(10)]).findings, [])

    def test_a_checkout_without_guids_is_refused(self):
        with self.assertRaises(DataContractError) as raised:
            co.compare_with_checkout(co.validate_mlos(mlos()), mlos(), pd.DataFrame({'x': [1]}))
        self.assertEqual(raised.exception.code, 'no_guid_in_checkout')

    def test_nothing_shared_warns_that_everything_is_replaced(self):
        report = self.compare([f'x{i}' for i in range(30)])
        self.assertEqual(codes(report), ['no_shared_guids'])
        self.assertIn('30', report.findings[0].message)

    def test_many_removed_warns_only_above_the_share(self):
        self.assertEqual(codes(self.compare([f'g{i}' for i in range(10)] + ['x1', 'x2', 'x3', 'x4'])), ['many_removed'])
        self.assertEqual(self.compare([f'g{i}' for i in range(10)] + ['x1']).findings, [])

    def test_a_small_checkout_is_too_small_for_a_share(self):
        self.assertEqual(self.compare(['g0', 'x1']).findings, [])

    def test_an_empty_checkout_is_fine(self):
        self.assertEqual(self.compare([]).findings, [])


class TheResult(unittest.TestCase):
    def report(self):
        return co.validate_mlos(mlos())

    def test_matching_counts_and_codes_pass(self):
        updated = mlos().assign(ward_code='01')
        self.assertEqual(co.check_output(self.report(), {'settlements_after': 10}, updated, 10).findings, [])

    def test_a_different_count_is_flagged(self):
        report = co.check_output(self.report(), {'settlements_after': 8}, mlos(), 10)
        self.assertEqual(codes(report), ['checkout_count_differs'])

    def test_an_unknown_count_is_not_flagged(self):
        self.assertEqual(co.check_output(self.report(), {'settlements_after': None}, mlos(), 10).findings, [])

    def test_settlements_with_no_ward_code_are_counted_and_the_wards_named(self):
        updated = mlos(ward_name=['Dala'] * 3 + ['Gwale'] * 7).assign(ward_code=[None] * 3 + ['02'] * 7)
        report = co.check_output(self.report(), {'settlements_after': 10}, updated, 10)
        self.assertEqual(codes(report), ['no_ward_code'])
        self.assertIn('Dala', report.findings[0].message)
        self.assertEqual(report.findings[0].details['rows'], 3)


if __name__ == '__main__':
    unittest.main()
