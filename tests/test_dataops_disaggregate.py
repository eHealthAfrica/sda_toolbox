"""Tests for the Disaggregate data checks (toolbox/dataops/disaggregate.py).

Run from the repo root:  python -m unittest tests.test_dataops_disaggregate -v
Pandas only: the tool's own column lookup (get_admin_col, which needs the spatial libraries) is replaced by
`find_admin_cols`, the way the other DataOps checks are tested.
"""
import asyncio
import unittest

import numpy as np
import pandas as pd
from starlette.responses import PlainTextResponse

from tests import test_reliability as base  # noqa: F401  (throwaway DB, puts the package on sys.path)
from tests.test_reliability import asgi_call, latest_job, make_app

from toolbox.errors import DataContractError
from toolbox.dataops import disaggregate as checks
from toolbox.dataops.checks import Report


def admin(data):
    names = {'state': 'State', 'lga': 'LGA', 'ward': 'Ward'}
    return {key: (name if name in data.columns else None) for key, name in names.items()}


def mlos(n=12, **over):
    data = {
        'State': ['Kano'] * n,
        'LGA': [f'Lga{i % 3}' for i in range(n)],
        'Ward': [f'Ward{i % 4}' for i in range(n)],
        'Settlement': [f'Place{i}' for i in range(n)],
    }
    data.update(over)
    return pd.DataFrame(data)


def validate(data=None, level='ward', **kwargs):
    data = mlos() if data is None else data
    return checks.validate_input(data, level, find_admin_cols=kwargs.pop('find_admin_cols', admin), **kwargs)


def codes(report):
    return [f.code for f in report.findings]


def finding(report, code):
    return next(f for f in report.findings if f.code == code)


class SheetNames(unittest.TestCase):
    def test_a_group_name_reads_as_words(self):
        self.assertEqual(checks.sheet_name('Kano_Dala_Gwale'), 'Kano Dala Gwale')

    def test_it_is_cut_to_the_31_characters_excel_allows(self):
        name = checks.sheet_name('Kano_Dala_' + 'x' * 60)
        self.assertEqual(len(name), 31)

    def test_a_slash_becomes_a_dash_as_it_always_did(self):
        self.assertEqual(checks.sheet_name('Kano_Dala_Gwale/Rimin'), 'Kano Dala Gwale-Rimin')

    def test_the_other_characters_excel_refuses_are_replaced_too(self):
        name = checks.sheet_name('A[1]:B*C?D\\E')
        self.assertEqual(name, 'A-1--B-C-D-E')

    def test_a_name_that_is_empty_gets_a_name(self):
        self.assertEqual(checks.sheet_name(''), 'Unnamed')
        self.assertEqual(checks.sheet_name('   '), 'Unnamed')

    def test_a_name_may_not_start_or_end_with_an_apostrophe(self):
        self.assertEqual(checks.sheet_name("'Kano_Dala'"), 'Kano Dala')


class InputThatStopsTheRun(unittest.TestCase):
    def refusal(self, *args, **kwargs):
        with self.assertRaises(DataContractError) as caught:
            validate(*args, **kwargs)
        return caught.exception

    def test_an_empty_file_is_refused(self):
        self.assertEqual(self.refusal(mlos(0)).code, 'empty_mlos')

    def test_missing_columns_are_all_named_at_once(self):
        error = self.refusal(mlos().drop(columns=['LGA', 'Ward']))
        self.assertEqual(error.code, 'missing_admin_columns')
        self.assertIn('no usable LGA, ward columns', error.message)

    def test_a_single_missing_column_is_singular(self):
        self.assertIn('no usable ward column.', self.refusal(mlos().drop(columns=['Ward'])).message)

    def test_every_level_needs_all_three_columns(self):
        for level in ('state', 'lga', 'ward'):
            self.assertEqual(self.refusal(mlos().drop(columns=['Ward']), level).code, 'missing_admin_columns')

    def test_a_finder_that_raises_is_refused_not_crashed(self):
        def failing(data):
            raise ValueError('no match')
        self.assertEqual(self.refusal(find_admin_cols=failing).code, 'missing_admin_columns')

    def test_a_ward_column_of_numbers_is_refused_for_the_ward_level(self):
        error = self.refusal(mlos(Ward=list(range(12))), 'ward')
        self.assertEqual(error.code, 'wrong_column_type')
        self.assertIn("'Ward' (12 values)", error.message)

    def test_a_mixture_of_text_and_numbers_is_refused(self):
        wards = ['Ward1'] * 10 + [7, 8]
        error = self.refusal(mlos(Ward=wards), 'ward')
        self.assertIn("'Ward' (2 values)", error.message)

    def test_an_empty_column_that_reads_back_as_float_is_refused(self):
        error = self.refusal(mlos(LGA=[np.nan] * 12), 'lga')
        self.assertEqual(error.code, 'wrong_column_type')

    def test_only_the_columns_of_the_chosen_level_are_judged(self):
        self.assertEqual(validate(mlos(Ward=list(range(12))), 'lga').findings, [])
        self.assertEqual(validate(mlos(Ward=list(range(12)), LGA=list(range(12))), 'state').findings, [])

    def test_blank_names_in_a_text_column_do_not_stop_it(self):
        wards = ['Ward1'] * 10 + [None, np.nan]
        self.assertEqual(validate(mlos(Ward=wards), 'ward').findings, [])


class InputWarnings(unittest.TestCase):
    def test_clean_input_has_no_findings(self):
        report = validate()
        self.assertEqual(report.findings, [])
        self.assertEqual(report.headers(), {})

    def test_the_level_is_not_case_sensitive(self):
        self.assertEqual(validate(level='LGA').findings, [])


def sizes(names, each=2):
    return pd.Series([each] * len(names), index=list(names))


class Groups(unittest.TestCase):
    def check(self, group_sizes, rows_in=None, level='ward'):
        rows_in = int(group_sizes.sum()) if rows_in is None else rows_in
        return checks.check_groups(Report('t'), group_sizes, rows_in, level)

    def test_ordinary_groups_have_no_findings(self):
        self.assertEqual(self.check(sizes(['Kano_Dala_A', 'Kano_Dala_B', 'Kano_Gwale_C'])).findings, [])

    def test_no_groups_at_all_is_refused(self):
        with self.assertRaises(DataContractError) as caught:
            self.check(pd.Series([], dtype=int), rows_in=50, level='lga')
        self.assertEqual(caught.exception.code, 'no_sheets')
        self.assertIn('None of the 50 settlements', caught.exception.message)

    def test_settlements_without_a_group_are_counted(self):
        found = finding(self.check(sizes(['Kano_Dala_A'], 10), rows_in=13), 'rows_left_out')
        self.assertFalse(found.fatal)
        self.assertEqual(found.details['left_out'], 3)
        self.assertIn('3 of 13 settlements have no state, LGA or ward name', found.message)

    def test_the_names_a_level_needs_are_named(self):
        self.assertIn('have no state name', finding(self.check(sizes(['Kano'], 5), rows_in=6, level='state'), 'rows_left_out').message)
        self.assertIn('no state or LGA name', finding(self.check(sizes(['Kano_Dala'], 5), rows_in=6, level='lga'), 'rows_left_out').message)

    def test_long_names_that_start_the_same_way_share_a_sheet(self):
        stem = 'Kano_Dala_Gwagwarwa_Ward_Number_'
        found = finding(self.check(sizes([stem + 'One', stem + 'Two', 'Kano_Dala_Other'])), 'shared_sheet_names')
        self.assertFalse(found.fatal)
        self.assertEqual(len(found.details['sheets']), 1)
        self.assertIn('2 wards share 1 sheet name', found.message)
        self.assertIn('overwrite one another', found.message)

    def test_names_that_differ_only_after_the_replacement_are_caught_too(self):
        found = finding(self.check(sizes(['Kano_Dala_A/B', 'Kano_Dala_A:B'])), 'shared_sheet_names')
        self.assertEqual(sorted(next(iter(found.details['sheets'].values()))), ['Kano_Dala_A/B', 'Kano_Dala_A:B'])

    def test_distinct_names_are_not_flagged(self):
        self.assertNotIn('shared_sheet_names', codes(self.check(sizes([f'Kano_Dala_Ward{i}' for i in range(40)]))))

    def test_a_workbook_with_very_many_sheets_is_warned_about(self):
        found = finding(self.check(sizes([f'K_D_W{i}' for i in range(checks.MANY_SHEETS + 1)], 1)), 'very_many_sheets')
        self.assertEqual(found.details['sheets'], checks.MANY_SHEETS + 1)
        self.assertFalse(found.fatal)

    def test_exactly_the_limit_is_fine(self):
        self.assertNotIn('very_many_sheets', codes(self.check(sizes([f'K_D_W{i}' for i in range(checks.MANY_SHEETS)], 1))))

    def test_every_finding_but_the_empty_workbook_is_a_warning(self):
        stem = 'Kano_Dala_Gwagwarwa_Ward_Number_'
        report = self.check(sizes([stem + 'One', stem + 'Two']), rows_in=9)
        self.assertEqual(report.fatal, [])
        self.assertEqual(sorted(codes(report)), ['rows_left_out', 'shared_sheet_names'])


class WhatTheRouteBuilds(unittest.TestCase):
    """The groups the check sees are the groups the tool writes, built with the same name function."""

    def test_the_route_names_its_sheets_with_the_one_function(self):
        from tests.test_h7_routes import PACKAGE
        source = (PACKAGE / 'apps/aggregators/splitter.py').read_text(encoding='utf-8')
        self.assertIn('disaggregate_checks.sheet_name(level_code)', source)
        self.assertNotIn('.replace("/", "-")', source)


class ThroughTheJobTracker(unittest.TestCase):
    def run_app(self, handler):
        return asyncio.run(asgi_call(make_app(handler)))

    def test_warnings_reach_the_response_and_the_job_row(self):
        async def handler(request):
            report = checks.check_groups(Report('t'), sizes(['Kano_Dala_A'], 10), 12, 'ward')
            return PlainTextResponse('xlsx', headers=report.headers())

        sent, raised = self.run_app(handler)
        self.assertIsNone(raised)
        self.assertIn('rows_left_out', dict(sent[0]['headers'])[b'x-data-warning'].decode())
        job = latest_job()
        self.assertEqual(job['status'], 'completed')
        self.assertIn('rows_left_out', job['data_warning'])

    def test_a_refusal_is_a_422_filed_as_a_data_contract_problem(self):
        async def handler(request):
            validate(mlos().drop(columns=['Ward']))

        sent, raised = self.run_app(handler)
        self.assertIsNone(raised)
        self.assertEqual(sent[0]['status'], 422)
        job = latest_job()
        self.assertEqual((job['status'], job['error_category'], job['error_type']),
                         ('failed', 'data_contract', 'missing_admin_columns'))


if __name__ == '__main__':
    unittest.main()
