"""Tests for the micro plan input check (toolbox/dataops/microplan.py), the check in front of POST /microplan.

The route (extract_daily_plan) adds Day 1, Day 2 ... columns from the 'Days' column. It stopped with a Python
error when:
  * there is no 'Days' column                                  (was: NotFoundError 'Missing column')
  * 'Days' is empty, or holds numbers, or has no day number     (was: max() of an empty sequence / TypeError)
  * the file was already expanded                               (was: ValueError 'cannot insert Day 1, already exists')
Those are now refused up front with what to fix; the milder cases (a few rows without a day number, a day above 9,
a largest day of 0) come back as warnings.

Run from the repo root:  python -m unittest tests.test_dataops_microplan -v
Pandas only: the tool's column lookup is passed in, the way the other DataOps checks are tested.
"""
import os
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from tests import test_reliability as base  # noqa: F401  (throwaway DB, puts the package on sys.path)

from toolbox.errors import DataContractError
from toolbox.dataops import microplan as checks


def finder(data):
    return 'Days' if 'Days' in data.columns else None


def plan(days=None, **over):
    days = ['Day 1, Day 2', 'Day 2', 'Day 3', 'Day 1, Day 3'] if days is None else days
    data = {
        'State': ['Kano'] * len(days),
        'LGA': ['Dala'] * len(days),
        'Settlement': [f'Place{i}' for i in range(len(days))],
        'Days': days,
    }
    data.update(over)
    return pd.DataFrame(data)


def validate(data=None):
    return checks.validate_input(plan() if data is None else data, find_days_column=finder)


def refused(data=None):
    with unittest.TestCase().assertRaises(DataContractError) as caught:
        validate(data)
    return caught.exception


def codes(report):
    return [f.code for f in report.findings]


class AGoodPlan(unittest.TestCase):
    def test_it_passes_with_no_findings(self):
        report = validate()
        self.assertEqual(report.findings, [])
        self.assertEqual(report.headers(), {})

    def test_days_written_without_the_word_day_are_fine(self):
        self.assertEqual(validate(plan(['1, 2', '3', '2, 3'])).findings, [])

    def test_rows_with_no_days_at_all_are_fine(self):
        report = validate(plan(['Day 1', None, 'Day 2', np.nan]))
        self.assertEqual(report.findings, [])

    def test_the_largest_day_is_read_the_way_the_tool_reads_it(self):
        self.assertEqual(checks.campaign_days(pd.Series(['Day 1, Day 4', 'Day 2'])), 4)
        self.assertEqual(checks.campaign_days(pd.Series(['Day 10'])), 1)       # digit by digit, as determine_campaign_days does
        self.assertEqual(checks.campaign_days(pd.Series(['TBD'])), 0)


class RefusedInput(unittest.TestCase):
    def test_a_file_with_no_rows(self):
        error = refused(plan([]))
        self.assertEqual(error.code, 'empty_microplan')

    def test_no_days_column(self):
        error = refused(plan().rename(columns={'Days': 'Activity day'}))
        self.assertEqual(error.code, 'missing_days_column')
        self.assertIn("no 'Days' column", error.message)
        self.assertIn("'Activity day'", error.message)          # the columns found are named, to spot the right one
        self.assertIn('Rename', error.message)

    def test_a_lookup_that_fails_is_a_missing_column_too(self):
        def broken(_data):
            raise RuntimeError('matcher failed')

        with self.assertRaises(DataContractError) as caught:
            checks.validate_input(plan(), find_days_column=broken)
        self.assertEqual(caught.exception.code, 'missing_days_column')

    def test_a_days_column_with_no_values(self):
        error = refused(plan([None, np.nan, None]))
        self.assertEqual(error.code, 'no_days_values')

    def test_a_days_column_of_numbers(self):
        error = refused(plan([1, 2, 3]))
        self.assertEqual(error.code, 'days_not_text')
        self.assertIn("'Days'", error.message)
        self.assertIn('Day 1, Day 3', error.message)

    def test_numbers_mixed_with_text(self):
        # set_dip would pass the number to re.findall and stop with a TypeError
        error = refused(plan(['Day 1', 2, 'Day 3']))
        self.assertEqual(error.code, 'days_not_text')

    def test_no_entry_has_a_day_number(self):
        error = refused(plan(['TBD', 'Monday', 'Tuesday']))
        self.assertEqual(error.code, 'days_without_numbers')
        self.assertIn("'TBD'", error.message)
        self.assertIn('Day 1, Day 3', error.message)

    def test_a_plan_that_was_already_expanded(self):
        data = plan()
        data['Day 1'] = 'Yes'
        data['Day 2'] = None
        error = refused(data)
        self.assertEqual(error.code, 'day_columns_exist')
        self.assertIn('Day 1', error.message)
        self.assertIn('Day 2', error.message)
        self.assertIn('expanded already', error.message)

    def test_a_day_column_the_plan_would_not_add_is_left_alone(self):
        # the plan only goes to Day 3, so a stray 'Day 7' column cannot collide
        data = plan()
        data['Day 7'] = 'x'
        self.assertEqual(validate(data).findings, [])

    def test_the_message_comes_from_the_check_not_from_pandas(self):
        for bad in (plan([None, None]), plan([1, 2]), plan(['a', 'b']), plan().assign(**{'Day 1': 'Yes'})):
            self.assertNotIn('empty sequence', refused(bad).message)
            self.assertNotIn('cannot insert', refused(bad).message)


class Warnings(unittest.TestCase):
    def test_some_rows_have_no_day_number(self):
        report = validate(plan(['Day 1', 'TBD', 'Day 2', 'n/a']))
        self.assertEqual(codes(report), ['days_without_numbers_some'])
        message = report.findings[0].message
        self.assertIn('2 rows', message)
        self.assertIn("'TBD'", message)
        self.assertFalse(report.findings[0].fatal)

    def test_a_day_above_nine_is_flagged(self):
        report = validate(plan(['Day 1', 'Day 10', 'Day 2']))
        self.assertEqual(codes(report), ['multi_digit_days'])
        self.assertIn("'Day 10'", report.findings[0].message)
        self.assertIn('digit by digit', report.findings[0].message)

    def test_a_largest_day_of_zero(self):
        report = validate(plan(['Day 0', 'Day 0']))
        self.assertEqual(codes(report), ['no_day_columns'])

    def test_warnings_travel_in_the_response_header(self):
        headers = validate(plan(['Day 1', 'TBD'])).headers()
        self.assertIn('X-Data-Warning', headers)
        self.assertIn('days_without_numbers_some', headers['X-Data-Warning'])

    def test_warnings_never_block(self):
        validate(plan(['Day 1', 'TBD', 'Day 12']))     # does not raise


class AChosenColumn(unittest.TestCase):
    """The person picks the activity day column (day_col), so the check looks at that one, not at 'Days'."""

    def renamed(self, **kwargs):
        return plan(**kwargs).rename(columns={'Days': 'Activity days'})

    def test_a_column_with_any_name_is_checked_and_passes(self):
        report = checks.validate_input(self.renamed(), 'Activity days', find_days_column=finder)
        self.assertEqual(report.findings, [])

    def test_the_lookup_for_a_Days_column_is_not_used_when_one_is_chosen(self):
        def never(_data):
            raise AssertionError('the lookup should not run')

        checks.validate_input(self.renamed(), 'Activity days', find_days_column=never)

    def test_a_chosen_column_that_is_not_in_the_file(self):
        with self.assertRaises(DataContractError) as caught:
            checks.validate_input(plan(), 'Activity days', find_days_column=finder)
        self.assertEqual(caught.exception.code, 'missing_days_column')
        self.assertIn("'Activity days' is not in the micro plan file", caught.exception.message)
        self.assertIn("'Settlement'", caught.exception.message)           # the columns found are named
        self.assertIn('Choose the column', caught.exception.message)

    def test_a_blank_choice(self):
        with self.assertRaises(DataContractError) as caught:
            checks.validate_input(plan(), '  ', find_days_column=finder)
        self.assertEqual(caught.exception.code, 'missing_days_column')
        self.assertIn('No activity day column was chosen', caught.exception.message)

    def test_the_chosen_column_is_the_one_whose_values_are_checked(self):
        data = plan(['TBD', 'n/a', 'x', 'y']).rename(columns={'Days': 'Activity days'})
        data['Days'] = ['Day 1', 'Day 2', 'Day 3', 'Day 1']              # a decoy that would pass
        with self.assertRaises(DataContractError) as caught:
            checks.validate_input(data, 'Activity days', find_days_column=finder)
        self.assertEqual(caught.exception.code, 'days_without_numbers')
        self.assertIn("'Activity days'", caught.exception.message)

    def test_the_other_column_the_plan_would_add_is_checked_against_the_chosen_one(self):
        data = self.renamed()
        data['Day 1'] = 'Yes'
        with self.assertRaises(DataContractError) as caught:
            checks.validate_input(data, 'Activity days', find_days_column=finder)
        self.assertEqual(caught.exception.code, 'day_columns_exist')


class TheToolItself(unittest.TestCase):
    """The 'Days' column is the one the lookup found, not a literal 'Days'."""

    def test_the_expansion_uses_the_column_it_found(self):
        package = Path(os.environ.get('TOOLBOX_SRC_DIR', Path(__file__).resolve().parents[1] / 'src' / 'toolbox'))
        source = (package / 'mlos' / 'planfeld' / 'microplan' / 'mp.py').read_text(encoding='utf-8')
        self.assertNotIn("microplan['Days']", source)
        self.assertIn('microplan[activity_day_col]', source)
        self.assertIn('def populate_daily_implementation_plan(microplan: pd.DataFrame, activity_day_col: str)', source)


if __name__ == '__main__':
    unittest.main()
