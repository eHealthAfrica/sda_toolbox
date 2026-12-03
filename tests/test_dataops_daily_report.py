"""Tests for the daily report's input check (toolbox/dataops/daily_report.py), H6.

The report (POST /reports/daily) stopped with a Python error in three situations, none of them expected
behaviour, and now they are refused before any chart is drawn, with what to fix:
  * a campaign day column whose name has no digit            (was: AttributeError 'NoneType' has no 'group')
  * a settlement with no state                               (was: a pydantic validation error from PostReport)
  * a coverage column that mixes numbers and text            (was: '<' not supported between 'str' and 'float')
plus the quieter ones: coverage values that are not categories (refused when none is, a warning otherwise).

Run from the repo root:  python -m unittest tests.test_dataops_daily_report -v
Pandas only: the tool's column lookup and the coverage categories are passed in, the way the other DataOps
checks are tested.
"""
import asyncio
import unittest

import numpy as np
import pandas as pd
from starlette.responses import PlainTextResponse

from tests import test_reliability as base  # noqa: F401  (throwaway DB, puts the package on sys.path)
from tests.test_reliability import asgi_call, latest_job, make_app

from toolbox.errors import DataContractError
from toolbox.dataops import daily_report as checks

KNOWN = ['Fully Covered', 'Partially Covered', 'Poorly Covered', 'No Coverage']


def admin(data):
    names = {'state': 'State', 'lga': 'LGA', 'ward': 'Ward', 'settlement': 'Settlement'}
    return {key: (name if name in data.columns else None) for key, name in names.items()}


def settlements(n=8, **over):
    data = {
        'State': ['Kano'] * (n // 2) + ['Jigawa'] * (n - n // 2),
        'LGA': [f'Lga{i % 3}' for i in range(n)],
        'Ward': [f'Ward{i % 4}' for i in range(n)],
        'Settlement': [f'Place{i}' for i in range(n)],
        'day_6': ['Visited'] * n,
        'Coverage': [KNOWN[i % 4] for i in range(n)],
    }
    data.update(over)
    return pd.DataFrame(data)


def validate(data=None, day='day_6', coverage='Coverage', **kwargs):
    data = settlements() if data is None else data
    return checks.validate_input(data, day, coverage, find_admin_cols=kwargs.pop('find_admin_cols', admin),
                                 known_values=kwargs.pop('known_values', KNOWN), **kwargs)


def refused(data=None, **kwargs):
    with unittest.TestCase().assertRaises(DataContractError) as caught:
        validate(data, **kwargs)
    return caught.exception


def codes(report):
    return [f.code for f in report.findings]


class AGoodSettlementList(unittest.TestCase):
    def test_it_passes_with_no_findings(self):
        report = validate()
        self.assertEqual(report.findings, [])
        self.assertEqual(report.headers(), {})

    def test_a_day_column_named_with_a_number_in_any_form_is_fine(self):
        for name in ('day_6', 'Day 6', 'Visitation Day 12', 'D6'):
            data = settlements().rename(columns={'day_6': name})
            self.assertEqual(validate(data, day=name).findings, [], name)


class TheThreeCrashesAreBadInput(unittest.TestCase):
    def test_a_day_column_without_a_number_in_its_name(self):
        data = settlements().rename(columns={'day_6': 'Visitation'})
        error = refused(data, day='Visitation')
        self.assertEqual(error.code, 'campaign_day_without_number')
        self.assertIn("'Visitation'", error.message)
        self.assertIn("'day_6'", error.message)            # says what the name should look like

    def test_a_settlement_with_no_state(self):
        states = ['Kano', None, 'Kano', '  ', 'Jigawa', 'Jigawa', np.nan, 'Jigawa']
        error = refused(settlements(State=states))
        self.assertEqual(error.code, 'blank_state')
        self.assertIn('3 settlements', error.message)
        self.assertIn('Place1', error.message)             # names the settlements to fix

    def test_one_settlement_with_no_state_reads_in_the_singular(self):
        error = refused(settlements(State=['Kano'] * 7 + [None]))
        self.assertIn('1 settlement (for example Place7) has no state', error.message)

    def test_a_state_that_is_a_number(self):
        error = refused(settlements(State=[1, 2] * 4))
        self.assertEqual(error.code, 'blank_state')

    def test_a_coverage_column_of_numbers(self):
        error = refused(settlements(Coverage=[1, 2, 3, 4, 1, 2, 3, 4]))
        self.assertEqual(error.code, 'coverage_not_text')
        self.assertIn('Fully Covered', error.message)

    def test_a_coverage_column_of_numbers_mixed_with_text(self):
        values = ['Fully Covered', 3, 'No Coverage', 'Poorly Covered', 1.5, 'No Coverage', 'Fully Covered', 'No Coverage']
        self.assertEqual(refused(settlements(Coverage=values)).code, 'coverage_not_text')


class ColumnsAndFiles(unittest.TestCase):
    def test_an_empty_list(self):
        self.assertEqual(refused(settlements().iloc[0:0]).code, 'empty_settlements')

    def test_a_column_name_that_is_not_in_the_file_says_what_is_close(self):
        error = refused(settlements(), day='Day_6')
        self.assertEqual(error.code, 'missing_columns')
        self.assertIn("'Day_6'", error.message)
        self.assertIn("Found similar: 'day_6' for 'Day_6'", error.message)
        self.assertIn('exactly', error.message)

    def test_a_missing_coverage_column(self):
        self.assertEqual(refused(settlements(), coverage='Status').code, 'missing_columns')

    def test_no_state_or_lga_column(self):
        error = refused(settlements().drop(columns=['LGA']))
        self.assertEqual(error.code, 'missing_admin_columns')
        self.assertIn('LGA column', error.message)

    def test_a_lookup_that_itself_fails_is_the_same_message(self):
        def broken(data):
            raise RuntimeError('could not detect')
        self.assertEqual(refused(find_admin_cols=broken).code, 'missing_admin_columns')


class CoverageValues(unittest.TestCase):
    def test_no_value_a_category_is_refused_with_the_spelling_to_use(self):
        error = refused(settlements(Coverage=['fully covered', 'NO COVERAGE'] * 4))
        self.assertEqual(error.code, 'no_coverage_categories')
        self.assertIn("'fully covered' should be 'Fully Covered'", error.message)
        self.assertIn("'NO COVERAGE' should be 'No Coverage'", error.message)

    def test_wholly_unrelated_values_are_refused_listing_the_categories(self):
        error = refused(settlements(Coverage=['Visited', 'Not Visited'] * 4))
        self.assertEqual(error.code, 'no_coverage_categories')
        self.assertIn('Fully Covered, Partially Covered, Poorly Covered, No Coverage', error.message)

    def test_an_empty_coverage_column(self):
        self.assertEqual(refused(settlements(Coverage=[None] * 8)).code, 'no_coverage_values')

    def test_some_values_not_categories_is_a_warning_with_the_count(self):
        values = ['Fully Covered'] * 5 + ['covered', 'Unknown', 'Unknown']
        report = validate(settlements(Coverage=values))
        self.assertEqual(codes(report), ['unknown_coverage_values'])
        warning = report.warnings[0]
        self.assertIn('3 settlements', warning.message)
        self.assertIn('Unknown', warning.message)
        self.assertEqual(warning.details['rows'], 3)

    def test_blanks_in_coverage_are_not_a_warning(self):
        self.assertEqual(validate(settlements(Coverage=['Fully Covered', None] * 4)).findings, [])


class WarningsNeverBlock(unittest.TestCase):
    def test_a_settlement_with_no_lga_is_left_out_of_the_lga_charts(self):
        lga = ['A', 'B', None, 'A', 'B', 'A', 'B', '']
        report = validate(settlements(LGA=lga))
        self.assertEqual(codes(report), ['blank_lga'])
        self.assertIn('2 settlements', report.warnings[0].message)
        self.assertFalse(report.fatal)

    def test_a_day_column_with_no_values_gives_empty_daily_charts(self):
        report = validate(settlements(day_6=[None] * 8))
        self.assertEqual(codes(report), ['no_rows_for_day'])
        self.assertIn('daily charts will be empty', report.warnings[0].message)

    def test_warnings_become_the_response_header(self):
        report = validate(settlements(LGA=[None] * 8))
        self.assertIn('blank_lga', report.headers()['X-Data-Warning'])

    def test_a_report_with_no_charts_is_a_warning(self):
        report = checks.check_output(validate(), [])
        self.assertEqual(codes(report), ['no_charts'])
        self.assertEqual(checks.check_output(validate(), ['chart']).findings, [])

    def test_several_problems_are_all_reported_in_one_refusal(self):
        data = settlements(State=[None] * 8, Coverage=[1] * 8)
        error = refused(data)
        self.assertIn(error.code, ('blank_state', 'coverage_not_text'))


class WhereTheKnownValuesLive(unittest.TestCase):
    def test_the_check_and_the_charts_read_the_same_list(self):
        from tests.test_h7_routes import PACKAGE
        source = (PACKAGE / 'reporting/prep.py').read_text(encoding='utf-8')
        self.assertIn('SCHEME_ORDER = {', source)
        self.assertIn('SCHEME_ORDER.get(scheme.value)', source)
        check = (PACKAGE / 'dataops/daily_report.py').read_text(encoding='utf-8')
        self.assertIn("SCHEME_ORDER['COVERAGE']", check)


class ThroughTheJobTracker(unittest.TestCase):
    def run_app(self, handler):
        return asyncio.run(asgi_call(make_app(handler)))

    def test_warnings_reach_the_response_and_the_job_row(self):
        async def handler(request):
            return PlainTextResponse('charts', headers=validate(settlements(LGA=[None] * 8)).headers())

        sent, raised = self.run_app(handler)
        self.assertIsNone(raised)
        self.assertIn('blank_lga', dict(sent[0]['headers'])[b'x-data-warning'].decode())
        job = latest_job()
        self.assertEqual(job['status'], 'completed')
        self.assertIn('blank_lga', job['data_warning'])

    def test_a_refusal_is_a_422_filed_as_a_data_contract_problem(self):
        async def handler(request):
            validate(settlements(State=[None] * 8))

        sent, raised = self.run_app(handler)
        self.assertIsNone(raised)
        self.assertEqual(sent[0]['status'], 422)
        job = latest_job()
        self.assertEqual((job['status'], job['error_category'], job['error_type']),
                         ('failed', 'data_contract', 'blank_state'))


if __name__ == '__main__':
    unittest.main()
