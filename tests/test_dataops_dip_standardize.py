"""Tests for standardizing a DIP: the cell readers and the input check (toolbox/dataops/dip_standardize.py) and the
tool behind POST /microplan/standardize (dip_tools.standardize_dip).

What the route does to a digitized micro plan:
  * the activity day column becomes "Day 1, 3": every digit written is a day, once each, in order (no limit to 1 to 4);
  * the team code column becomes a three-digit code ("12/13" -> "012" and "013"), a settlement with several teams
    getting a row for each (or, with split_teams off, the codes joined by ";" in one cell); an H2H prefix is dropped
    ("H2H12" -> "012") and SP / FP (Special Team / Fixed Post) are kept ("SP03" -> "SP003");
  * a unique_team_code column (LGA_Ward_Team) is added when the LGA and Ward columns are found.

Only a file there is nothing to standardize is refused up front, with what to fix: an empty file, a day or team column
that is not in the file, or the same column for both. A row that breaks a rule never stops the run: it is standardized
as far as it can be, kept as written where it cannot be read, and listed on the QC review (qc_issues), and the check
only warns.

Run from the repo root:  python -m unittest tests.test_dataops_dip_standardize -v
Pandas only: the column lookups are passed in, and the tool is loaded with stand-ins for the fuzzy matchers.
"""
import importlib.util
import os
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from tests import test_reliability as base  # noqa: F401  (throwaway DB, puts the package on sys.path)

from toolbox.errors import DataContractError
from toolbox.dataops import dip_standardize as checks

PACKAGE = Path(os.environ.get('TOOLBOX_SRC_DIR', Path(__file__).resolve().parents[1] / 'src' / 'toolbox'))


def plan(days=None, teams=None, **over):
    days = ['Day 1, Day 2', 'day 3', '4', 'Day 1 & 3'] if days is None else days
    teams = ['12', '13/14', '7', '15'][:len(days)] if teams is None else teams
    data = {
        'State': ['Kano'] * len(days),
        'LGA': ['Dala'] * len(days),
        'Ward': ['Gwale', 'Gwale', 'Yalwa', 'Yalwa'][:len(days)] + ['Yalwa'] * max(0, len(days) - 4),
        'Settlement': [f'Place{i}' for i in range(len(days))],
        'Day of Activity': days,
        'Team Code': teams,
    }
    data.update(over)
    return pd.DataFrame(data)


def day_finder(data):
    return 'Day of Activity' if 'Day of Activity' in data.columns else None


def team_finder(data):
    return 'Team Code' if 'Team Code' in data.columns else None


def admin_finder(data, admin):
    return {'lga': 'LGA', 'ward': 'Ward'}[admin] if {'LGA', 'Ward'} <= set(data.columns) else None


def validate(data=None, day_col=None, team_col=None, split_teams=True):
    return checks.validate_input(
        plan() if data is None else data, day_col, team_col, split_teams,
        find_day_column=day_finder, find_team_column=team_finder, find_admin_column=admin_finder)


def refused(data=None, **kwargs):
    with unittest.TestCase().assertRaises(DataContractError) as caught:
        validate(data, **kwargs)
    return caught.exception


def codes(report):
    """The finding codes, without the count of rows for review that goes with any row that breaks a rule."""
    return [f.code for f in report.findings if f.code != 'rows_for_review']


def first(report):
    return [f for f in report.findings if f.code != 'rows_for_review'][0]


class TheDayReader(unittest.TestCase):
    def test_the_ways_a_day_is_written(self):
        for written, expected in [
            ('Day 1', 'Day 1'), ('day 3', 'Day 3'), ('DAY 2', 'Day 2'), ('4', 'Day 4'), ('1,3', 'Day 1, 3'),
            ('Day 1 & 3', 'Day 1, 3'), ('Day 3, Day 1', 'Day 1, 3'), ('Day 1/2/3', 'Day 1, 2, 3'),
            ('Day 2, 2, 2', 'Day 2'), (2, 'Day 2'), (2.0, 'Day 2'), ('  Day 1  ', 'Day 1')]:
            self.assertEqual(checks.standardize_day_entry(written), expected, written)

    def test_any_digit_is_a_day_not_only_one_to_four(self):
        self.assertEqual(checks.standardize_day_entry('Day 1, Day 5'), 'Day 1, 5')
        self.assertEqual(checks.standardize_day_entry('Day 7, 9, 6'), 'Day 6, 7, 9')
        self.assertEqual(checks.standardize_day_entry('Day 0, Day 2'), 'Day 2')        # 0 is not a day
        self.assertEqual(checks.standardize_day_entry('Day 1 to 7'), 'Day 1, 7')
        self.assertEqual(checks.standardize_day_entry(8), 'Day 8')

    def test_a_blank_or_dayless_entry_is_none(self):
        for written in (None, np.nan, '', '   ', 'TBD', 'Monday'):
            self.assertIsNone(checks.standardize_day_entry(written), repr(written))

    def test_a_number_of_two_digits_is_read_digit_by_digit_like_the_validator(self):
        self.assertEqual(checks.standardize_day_entry('Day 12'), 'Day 1, 2')


class TheTeamReader(unittest.TestCase):
    def test_a_code_is_padded_to_three(self):
        self.assertEqual(checks.split_team_codes('7'), ['007'])
        self.assertEqual(checks.split_team_codes(12), ['012'])
        self.assertEqual(checks.split_team_codes(12.0), ['012'])
        self.assertEqual(checks.split_team_codes('123'), ['123'])
        self.assertEqual(checks.split_team_codes(' 45 '), ['045'])

    def test_every_separator_splits_the_codes(self):
        for written in ('12/13', '12_13', '12,13', '12&13', '12;13', '12 / 13', '12-13'):
            self.assertEqual(checks.split_team_codes(written), ['012', '013'], written)

    def test_letters_around_the_number_are_a_prefix_not_part_of_the_code(self):
        self.assertEqual(checks.split_team_codes('HH008'), ['008'])
        self.assertEqual(checks.split_team_codes('HH008,HH011'), ['008', '011'])
        self.assertEqual(checks.split_team_codes('hh8'), ['008'])
        self.assertEqual(checks.split_team_codes('HH 008'), ['008'])
        self.assertEqual(checks.split_team_codes('HH008 / HH011 & HH012'), ['008', '011', '012'])
        self.assertEqual(checks.split_team_codes('HH008_HH011;12'), ['008', '011', '012'])

    def test_a_prefixed_code_is_still_split_when_it_is_two_codes_written_together(self):
        self.assertEqual(checks.split_team_codes('HH123587'), ['123', '587'])

    def test_a_code_that_is_not_numbers_and_letters_only_is_left_as_written(self):
        self.assertEqual(checks.team_numbers('HH008'), ['008'])
        self.assertEqual(checks.team_numbers('0801 234 5678'), ['0801 234 5678'])
        self.assertEqual(checks.team_numbers('12.5'), ['12.5'])
        self.assertEqual(checks.team_numbers('TBD'), ['TBD'])
        self.assertIsNone(checks.numbered_team_code('TBD'))

    def test_letters_between_numbers_separate_them(self):
        self.assertEqual(checks.split_team_codes('HH123HH456'), ['123', '456'])
        self.assertEqual(checks.split_team_codes('A12B3'), ['012', '003'])
        self.assertEqual(checks.split_team_codes('HH123HH456/HH7'), ['123', '456', '007'])

    def test_letters_after_the_number_are_discarded_like_a_prefix(self):
        for written, expected in (('99B', '099'), ('099B', '099'), ('9o', '009'), ('12A', '012'), ('HH12x', '012'),
                                  ('12a.', '012'), ('12 b', '012')):
            self.assertEqual(checks.split_team_codes(written), [expected], written)
        self.assertEqual(checks.split_team_codes('12&9o'), ['012', '009'])
        self.assertEqual(checks.split_team_codes('HH123HH456X'), ['123', '456'])

    def test_a_whole_number_written_with_decimals_is_an_integer(self):
        for written, expected in (('12.0', ['012']), ('5.0', ['005']), ('4.00', ['004']), ('6.', ['006']),
                                  (12.0, ['012']), ('12.0/13.0', ['012', '013']), ('HH8.0', ['008']),
                                  ('SP3.0', ['SP003']), ('H2H12.0', ['012']), ('123.0', ['123'])):
            self.assertEqual(checks.split_team_codes(written), expected, written)

    def test_a_number_with_other_decimals_is_not_a_team_code(self):
        self.assertEqual(checks.team_numbers('12.5'), ['12.5'])
        self.assertEqual(checks.split_team_codes('12.5'), ['12.5'])
        self.assertEqual([c for c, _t in checks.qc_issues('Day 1', '12.5')], ['team_code_not_number'])

    def test_a_zero_is_a_blank_cell(self):
        for written in (0, 0.0, '0', '0.0', '00', '000', ' 0 '):
            self.assertIsNone(checks.entry_text(written), repr(written))
            self.assertEqual(checks.split_team_codes(written), [], repr(written))
            self.assertIsNone(checks.standardize_day_entry(written), repr(written))
        self.assertEqual(checks.split_team_codes('0/12'), ['012'])           # a team 0 beside a real one is dropped
        self.assertEqual(checks.standardize_day_entry('4.0'), 'Day 4')
        self.assertEqual(checks.standardize_day_entry(4.0), 'Day 4')

    def test_a_prefixed_code_above_the_limit_is_still_too_large(self):
        self.assertEqual(checks.oversized_team_codes(['HH12345', 'HH008']), ['12345'])

    def test_the_h2h_prefix_is_dropped_and_the_number_adopted(self):
        for written in ('H2H12', 'h2h12', 'H2H 12', 'H2H-12', 'H2H_12', 'h2h:12', 'H2H.12'):
            self.assertEqual(checks.split_team_codes(written), ['012'], written)
        self.assertEqual(checks.split_team_codes('H2H12/H2H13'), ['012', '013'])
        self.assertEqual(checks.split_team_codes('H2H 7 & 8'), ['007', '008'])
        self.assertEqual(checks.split_team_codes('H2H123587'), ['123', '587'])

    def test_the_2_of_h2h_is_never_read_as_a_team(self):
        self.assertEqual(checks.numbered_team_code('H2H12'), ['12'])
        self.assertIsNone(checks.numbered_team_code('H2H'))
        self.assertEqual(checks.split_team_codes('H2H'), ['H2H'])        # nothing to adopt: kept as written

    def test_a_special_team_or_fixed_post_keeps_its_prefix_and_pads_the_number(self):
        for written, expected in (('SP03', 'SP003'), ('sp3', 'SP003'), ('SP003', 'SP003'), ('SP12', 'SP012'),
                                  ('FP7', 'FP007'), ('fp 07', 'FP007'), ('SP-03', 'SP003'), ('SP_3', 'SP003'),
                                  ('FP.12', 'FP012'), ('SP0123', 'SP123')):
            self.assertEqual(checks.split_team_codes(written), [expected], written)

    def test_special_and_ordinary_codes_can_share_a_cell(self):
        self.assertEqual(checks.split_team_codes('SP03/SP04'), ['SP003', 'SP004'])
        self.assertEqual(checks.split_team_codes('SP3;12'), ['SP003', '012'])
        self.assertEqual(checks.split_team_codes('H2H 5 & FP2'), ['005', 'FP002'])

    def test_sp_and_fp_are_only_a_prefix_when_they_start_a_word(self):
        self.assertEqual(checks.split_team_codes('HSP3'), ['003'])       # not a special team: the letters are dropped
        self.assertEqual(checks.split_team_codes('TFP12'), ['012'])

    def test_a_special_code_too_large_for_three_digits_is_kept_as_written(self):
        self.assertEqual(checks.split_team_codes('SP1234'), ['SP1234'])
        self.assertEqual(checks.oversized_team_codes(['SP1234', 'SP12', '8']), ['SP1234'])
        self.assertEqual(checks.special_team_code('SP03'), ('SP', '03', ''))
        self.assertIsNone(checks.special_team_code('HH03'))

    def test_a_blank_cell_has_no_codes(self):
        for written in (None, np.nan, '', '  ', ';'):
            self.assertEqual(checks.split_team_codes(written), [], repr(written))

    def test_codes_above_the_limit_are_found(self):
        self.assertEqual(checks.oversized_team_codes(['12', '99', '9/20000', 999, 1000.0, 'abc']), ['20000'])

    def test_a_code_of_four_digits_is_two_codes_of_two_digits(self):
        self.assertEqual(checks.split_team_codes('1234'), ['012', '034'])
        self.assertEqual(checks.split_team_codes(1234), ['012', '034'])
        self.assertEqual(checks.split_team_codes('9999'), ['099', '099'])

    def test_a_code_of_more_than_three_digits_only_for_its_leading_zeros_is_a_three_digit_code(self):
        self.assertEqual(checks.split_team_codes('0123'), ['123'])
        self.assertEqual(checks.split_team_codes('0012'), ['012'])
        self.assertEqual(checks.oversized_team_codes(['0123']), [])

    def test_a_code_of_an_even_number_of_digits_is_two_codes_written_together(self):
        self.assertEqual(checks.split_team_codes('123587'), ['123', '587'])
        self.assertEqual(checks.split_team_codes(123587), ['123', '587'])
        self.assertEqual(checks.split_team_codes(123587.0), ['123', '587'])
        self.assertEqual(checks.split_team_codes('012013'), ['012', '013'])      # leading zeros are kept in the halves

    def test_a_split_code_among_others(self):
        self.assertEqual(checks.split_team_codes('7/123587;9'), ['007', '123', '587', '009'])

    def test_a_split_code_is_no_longer_too_large(self):
        self.assertEqual(checks.oversized_team_codes(['123587']), [])

    def test_a_code_that_cannot_be_split_stays_too_large(self):
        # odd length, or a half of more than three digits (even when both halves are within 10000)
        for code in ('12345', '1234567', '12345678', '08012345678', '8012345678', '99999'):
            self.assertEqual(checks.oversized_team_codes([code]), [code], code)
            self.assertIsNone(checks.joined_team_codes(code), code)

    def test_no_half_is_more_than_three_digits(self):
        for code in ('123587', '012013', '999999', '100000'):
            self.assertTrue(all(len(part) <= 3 for part in checks.split_team_codes(code)), code)
        self.assertEqual(checks.split_team_codes('100000'), ['100'])           # the other half is a team 0: no team
        self.assertEqual(checks.oversized_team_codes(['1234567890']), ['1234567890'])

    def test_a_code_within_the_limit_is_never_split(self):
        for code in ('999', '100', '12', '7'):
            self.assertIsNone(checks.joined_team_codes(code), code)
            self.assertEqual(len(checks.split_team_codes(code)), 1)


class AGoodDip(unittest.TestCase):
    def test_it_passes_cleanly_apart_from_the_note_that_one_row_lists_two_teams(self):
        self.assertEqual(codes(validate()), ['settlements_with_several_teams'])

    def test_a_plan_with_one_team_each_has_no_findings(self):
        self.assertEqual(validate(plan(teams=['1', '2', '3', '4'])).findings, [])

    def test_the_findings_travel_in_the_header(self):
        self.assertIn('X-Data-Warning', validate().headers())


class RefusedInput(unittest.TestCase):
    def test_a_file_with_no_rows(self):
        self.assertEqual(refused(plan([], [])).code, 'empty_dip')

    def test_no_day_column(self):
        error = refused(plan().rename(columns={'Day of Activity': 'When'}))
        self.assertEqual(error.code, 'missing_day_column')
        self.assertIn("'When'", error.message)                  # the columns found are named
        self.assertIn('Choose the column', error.message)

    def test_no_team_column(self):
        error = refused(plan().rename(columns={'Team Code': 'Crew'}))
        self.assertEqual(error.code, 'missing_team_column')

    def test_a_chosen_column_that_is_not_in_the_file(self):
        error = refused(day_col='Nope')
        self.assertEqual(error.code, 'missing_day_column')
        self.assertIn("'Nope' is not in the DIP file", error.message)

    def test_a_blank_choice(self):
        error = refused(team_col='  ')
        self.assertEqual(error.code, 'missing_team_column')
        self.assertIn('No team code column was chosen', error.message)

    def test_the_same_column_for_both(self):
        error = refused(day_col='Team Code', team_col='Team Code')
        self.assertEqual(error.code, 'same_column')

    def test_rows_that_break_a_rule_never_refuse_the_file(self):
        for data in (plan([None, np.nan, ' '], [None, '', np.nan]),               # nothing on any row
                     plan(teams=['12', '08012345678', '7', '15']),               # a team code that cannot be split
                     plan(teams=['12', '12345', '7', '15']),
                     plan(['TBD', 'Day 9', 'x', None], ['A1', None, '99999', 'B'])):
            validate(data)                                                         # does not raise

    def test_a_lookup_that_fails_is_a_missing_column_too(self):
        def broken(_data):
            raise RuntimeError('matcher failed')

        with self.assertRaises(DataContractError) as caught:
            checks.validate_input(plan(), find_day_column=broken, find_team_column=team_finder, find_admin_column=admin_finder)
        self.assertEqual(caught.exception.code, 'missing_day_column')

    def test_the_lookup_is_not_used_for_a_column_that_was_chosen(self):
        def never(_data):
            raise AssertionError('the lookup should not run')

        checks.validate_input(
            plan(), 'Day of Activity', 'Team Code', find_day_column=never, find_team_column=never, find_admin_column=admin_finder)

    def test_the_message_comes_from_the_check_not_from_pandas(self):
        for bad in (plan([], []), plan().rename(columns={'Team Code': 'x'}), plan().rename(columns={'Day of Activity': 'x'})):
            self.assertNotIn('KeyError', refused(bad).message)


class Warnings(unittest.TestCase):
    def test_nothing_on_any_row_is_a_warning(self):
        report = validate(plan([None, np.nan, ' '], [None, '', np.nan]))
        self.assertIn('no_days_or_teams', codes(report))
        self.assertIn('rows_for_review', [f.code for f in report.findings])

    def test_a_team_code_that_is_too_large_is_a_warning_that_says_it_is_kept(self):
        report = validate(plan(teams=['12', '08012345678', '7', '15']))
        found = [f for f in report.findings if f.code == 'team_codes_too_large'][0]
        self.assertIn('08012345678', found.message)
        self.assertIn('kept as written', found.message)
        self.assertFalse(found.fatal)

    def test_prefixed_team_codes_are_a_warning_that_says_the_number_is_used(self):
        report = validate(plan(teams=['HH008', 'HH009,HH010', '7', '15']))
        found = [f for f in report.findings if f.code == 'team_codes_with_letters'][0]
        self.assertIn("'HH008' as 008", found.message)
        self.assertIn('the number is used', found.message)
        self.assertFalse(found.fatal)
        self.assertNotIn('rows_for_review', [f.code for f in report.findings])      # not a rule broken

    def test_prefixed_team_codes_are_not_reported_as_not_numbers(self):
        self.assertNotIn('team_codes_not_numbers', codes(validate(plan(teams=['HH008', 'HH009', '7', '15']))))

    def test_h2h_special_and_fixed_post_codes_raise_no_warning(self):
        report = validate(plan(teams=['H2H12', 'SP03', 'FP7/H2H8', 'sp 4']))
        self.assertEqual([c for c in codes(report) if c != 'settlements_with_several_teams'], [])

    def test_the_rows_for_review_are_counted_first(self):
        report = validate(plan(teams=['12', '12345', '7', '15']))
        self.assertEqual(report.findings[0].code, 'rows_for_review')
        self.assertIn('1 row is listed on the QC Review sheet', report.findings[0].message)

    def test_a_clean_plan_has_no_rows_for_review(self):
        self.assertNotIn('rows_for_review', [f.code for f in validate(plan(teams=['1', '2', '3', '4'])).findings])

    def test_rows_with_nothing_are_left_out(self):
        report = validate(plan(['Day 1', None, 'Day 2', ' '], ['1', None, '2', None]))
        self.assertIn('rows_dropped', codes(report))
        self.assertIn('2 rows have neither', first(report).message)

    def test_entries_without_a_day_number_are_left_blank(self):
        report = validate(plan(['Day 1', 'TBD', 'Monday', 'Day 2'], ['1', '2', '3', '4']))
        found = [f for f in report.findings if f.code == 'days_without_numbers'][0]
        self.assertIn("'TBD'", found.message)
        self.assertIn("'Monday'", found.message)
        self.assertFalse(found.fatal)

    def test_days_above_four_are_days_like_any_other(self):
        report = validate(plan(['Day 1, Day 5', 'Day 2', 'Day 3', 'Day 4'], ['1', '2', '3', '4']))
        self.assertEqual(codes(report), [])                      # days above 4 are days like any other

    def test_a_number_of_two_digits_is_flagged(self):
        report = validate(plan(['Day 12', 'Day 2', 'Day 3', 'Day 4'], ['1', '2', '3', '4']))
        self.assertIn('multi_digit_days', codes(report))
        self.assertIn('digit by digit', first(report).message)

    def test_rows_with_a_day_but_no_team_and_the_other_way_round(self):
        report = validate(plan(['Day 1', 'Day 2', None, 'Day 4'], ['1', None, '3', '4']))
        self.assertEqual(sorted(codes(report)), ['rows_without_day', 'rows_without_team'])

    def test_team_codes_that_are_not_numbers(self):
        report = validate(plan(teams=['TBD', '2', '3', '4']))
        found = [f for f in report.findings if f.code == 'team_codes_not_numbers'][0]
        self.assertIn("'TBD'", found.message)

    def test_codes_ending_with_a_letter_are_not_a_review_issue(self):
        report = validate(plan(teams=['12', '99B', '7', '15']))
        self.assertNotIn('team_codes_letter_suffix', codes(report))
        self.assertNotIn('rows_for_review', [f.code for f in report.findings])
        found = [f for f in report.findings if f.code == 'team_codes_with_letters'][0]
        self.assertIn("'99B' as 099", found.message)

    def test_zeros_and_whole_decimals_raise_no_warning(self):
        report = validate(plan(['0', 'Day 1', '4.0', 'Day 2'], ['0', '12.0', '5.0', '6.0']))
        self.assertEqual([c for c in codes(report) if c not in ('rows_dropped',)], [])

    def test_codes_written_together_are_not_reported(self):
        report = validate(plan(teams=['1', '123587', '3', '4']))
        self.assertEqual([f.code for f in report.findings if f.code.startswith('team_codes_')], [])
        self.assertNotIn('rows_for_review', [f.code for f in report.findings])

    def test_codes_written_together_count_as_several_teams_on_the_row(self):
        report = validate(plan(teams=['1', '123587', '3', '4']))
        self.assertIn('settlements_with_several_teams', codes(report))

    def test_several_teams_are_described_for_the_setting_chosen(self):
        split = [f for f in validate(split_teams=True).findings if f.code == 'settlements_with_several_teams'][0]
        joined = [f for f in validate(split_teams=False).findings if f.code == 'settlements_with_several_teams'][0]
        self.assertIn('own row', split.message)
        self.assertIn('joined by ;', joined.message)

    def test_no_admin_columns_means_no_unique_team_code(self):
        data = plan(teams=['1', '2', '3', '4']).drop(columns=['LGA', 'Ward'])
        self.assertEqual(codes(validate(data)), ['no_unique_team_code'])

    def test_warnings_never_block(self):
        validate(plan(['Day 9', None, 'x', 'Day 12'], ['1', None, 'B', '3/4']))      # does not raise


# ---- the tool itself --------------------------------------------------------

def load_tool():
    """dip_tools.py with the fuzzy matchers stood in for by exact-name lookups, so it loads without them."""
    def get_admin_col(data, admin, error='raise'):
        for column in data.columns:
            if isinstance(column, str) and column.lower() == admin:
                return column
        return None

    def find_column(data, name, error='raise'):
        for column in data.columns:
            if isinstance(column, str) and name.lower() in column.lower():
                return column
        raise KeyError(name)

    mlos = types.ModuleType('toolbox.mlos')
    mlos.get_admin_col = get_admin_col
    tools = types.ModuleType('toolbox.tools')
    tools.find_column = find_column
    with mock.patch.dict(sys.modules, {'toolbox.mlos': mlos, 'toolbox.tools': tools}):
        spec = importlib.util.spec_from_file_location(
            'dip_tools_under_test', PACKAGE / 'mlos' / 'planfeld' / 'microplan' / 'dip_tools.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


class TheReview(unittest.TestCase):
    def issue_codes(self, day, team):
        return [code for code, _text in checks.qc_issues(day, team)]

    def test_a_row_that_is_fine_has_no_issue(self):
        for day, team in (('Day 1, 3', '12'), ('2', '7/8'), (4, 15)):
            self.assertEqual(self.issue_codes(day, team), [], (day, team))

    def test_each_rule_has_its_code(self):
        self.assertEqual(self.issue_codes(None, None), ['left_out'])
        self.assertEqual(self.issue_codes('Day 1', None), ['no_team'])
        self.assertEqual(self.issue_codes(None, '12'), ['no_day'])
        self.assertEqual(self.issue_codes('TBD', '12'), ['no_day_number'])
        self.assertEqual(self.issue_codes('Day 1, Day 5', '12'), [])
        self.assertEqual(self.issue_codes('Day 12', '12'), ['multi_digit_day'])
        self.assertEqual(self.issue_codes('Day 1', '123587'), [])                  # split cleanly: no review
        self.assertEqual(self.issue_codes('Day 1', '08012345678'), ['team_code_too_large'])
        self.assertEqual(self.issue_codes('Day 1', '12345678'), ['team_code_too_large'])
        self.assertEqual(self.issue_codes('Day 1', 'TBD'), ['team_code_not_number'])

    def test_h2h_special_and_fixed_post_codes_are_not_issues(self):
        for team in ('H2H12', 'h2h 12/H2H13', 'SP03', 'sp-3', 'FP7', 'SP03,FP04', 'H2H8;SP3'):
            self.assertEqual(self.issue_codes('Day 1', team), [], team)

    def test_a_special_code_with_a_problem_is_reviewed(self):
        self.assertEqual(self.issue_codes('Day 1', 'SP1234'), ['team_code_too_large'])
        self.assertEqual(self.issue_codes('Day 1', 'SP03a'), [])             # a suffix is discarded
        self.assertEqual(self.issue_codes('Day 1', 'H2H'), ['team_code_not_number'])

    def test_a_prefixed_team_code_is_not_an_issue(self):
        self.assertEqual(self.issue_codes('Day 1', 'HH008'), [])
        self.assertEqual(self.issue_codes('Day 1', 'HH008,HH011'), [])

    def test_a_prefixed_code_that_is_still_wrong_is_named_as_written(self):
        text = dict(checks.qc_issues('Day 1', 'HH12345'))['team_code_too_large']
        self.assertIn("'HH12345'", text)
        self.assertEqual(self.issue_codes('Day 1', 'HH123587'), [])
        self.assertEqual(self.issue_codes('Day 1', 'A12B3'), [])

    def test_a_team_code_is_three_digits_at_most(self):
        self.assertEqual(self.issue_codes('Day 1', '1234'), [])               # 012 and 034
        self.assertEqual(self.issue_codes('Day 1', '123456'), [])             # 123 and 456
        self.assertEqual(self.issue_codes('Day 1', '12345'), ['team_code_too_large'])
        self.assertEqual(self.issue_codes('Day 1', '12498'), ['team_code_too_large'])

    def test_a_code_ending_with_a_letter_is_not_reviewed(self):
        for team in ('9o', '12&9o', '099B', '12A'):
            self.assertEqual(self.issue_codes('Day 1', team), [], team)
    def test_a_zero_day_and_team_is_an_empty_row(self):
        self.assertEqual(self.issue_codes(0, 0), ['left_out'])
        self.assertEqual(self.issue_codes('0', '0.0'), ['left_out'])
        self.assertEqual(self.issue_codes('Day 3', 0), ['no_team'])
        self.assertEqual(self.issue_codes(0, '12'), ['no_day'])
        self.assertEqual(self.issue_codes('Day 1', 'HH123HH456'), [])         # a prefix is fine, and so are two numbers

    def test_a_row_can_have_several_issues(self):
        self.assertEqual(self.issue_codes('TBD', '12345'), ['no_day_number', 'team_code_too_large'])
        self.assertEqual(self.issue_codes('Day 10', 'TBD/123587'), ['multi_digit_day', 'team_code_not_number'])

    def test_the_sentence_names_the_value(self):
        text = dict(checks.qc_issues('Day 1', '08012345678'))['team_code_too_large']
        self.assertIn("'08012345678'", text)
        self.assertIn('kept as written', text)


class TheTool(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = load_tool()

    def run_tool(self, data=None, **kwargs):
        return self.tool.standardize_dip(plan() if data is None else data, **kwargs)

    def test_the_days_and_teams_are_standardized_and_the_teams_split(self):
        result = self.run_tool(day_col='Day of Activity', team_col='Team Code')
        data = result.data
        self.assertEqual(data['Team Code'].tolist(), ['012', '013', '014', '007', '015'])
        self.assertEqual(data['Day of Activity'].tolist(), ['Day 1, 2', 'Day 3', 'Day 3', 'Day 4', 'Day 1, 3'])

    def test_prefixed_team_codes_are_standardized_to_their_number(self):
        data = self.run_tool(plan(['Day 1', 'Day 2', 'Day 3', 'Day 4'], ['HH008', 'HH008,HH011', 'HH12', 'hh7'])).data
        self.assertEqual(data['Team Code'].tolist(), ['008', '008', '011', '012', '007'])
        self.assertEqual(data['unique_team_code'].tolist()[:3], ['Dala_Gwale_008', 'Dala_Gwale_008', 'Dala_Gwale_011'])

    def test_prefixed_codes_stay_together_when_rows_are_not_split(self):
        data = self.run_tool(plan(teams=['HH008', 'HH008,HH011', '1', '2']), split_teams=False).data
        self.assertEqual(data['Team Code'].tolist(), ['008', '008;011', '001', '002'])

    def test_prefixed_team_codes_do_not_reach_the_review(self):
        self.assertEqual(len(self.run_tool(plan(teams=['HH008', 'HH008,HH011', 'HH12', 'hh7'])).review), 0)

    def test_h2h_is_dropped_and_special_and_fixed_post_teams_keep_their_prefix(self):
        data = self.run_tool(plan(['Day 1', 'Day 2', 'Day 3', 'Day 4'], ['H2H12', 'SP03', 'FP7', 'H2H 8/SP4'])).data
        self.assertEqual(data['Team Code'].tolist(), ['012', 'SP003', 'FP007', '008', 'SP004'])
        self.assertEqual(data['unique_team_code'].tolist()[:3],
                         ['Dala_Gwale_012', 'Dala_Gwale_SP003', 'Dala_Yalwa_FP007'])

    def test_special_codes_stay_together_when_rows_are_not_split(self):
        data = self.run_tool(plan(teams=['SP3', 'H2H 8/SP4', 'fp-1', '2']), split_teams=False).data
        self.assertEqual(data['Team Code'].tolist(), ['SP003', '008;SP004', 'FP001', '002'])

    def test_h2h_and_special_codes_do_not_reach_the_review(self):
        self.assertEqual(len(self.run_tool(plan(teams=['H2H12', 'SP03', 'FP7', 'H2H 8/SP4'])).review), 0)

    def test_the_unique_team_code_is_added(self):
        data = self.run_tool().data
        self.assertEqual(data['unique_team_code'].tolist()[:2], ['Dala_Gwale_012', 'Dala_Gwale_013'])

    def test_the_columns_are_looked_up_when_not_chosen(self):
        result = self.run_tool()
        self.assertEqual((result.day_col, result.team_col), ('Day of Activity', 'Team Code'))

    def test_without_splitting_the_codes_stay_in_one_cell(self):
        data = self.run_tool(split_teams=False).data
        self.assertEqual(len(data), 4)
        self.assertEqual(data['Team Code'].tolist(), ['012', '013;014', '007', '015'])

    def test_rows_with_neither_a_day_nor_a_team_are_left_out(self):
        data = self.run_tool(plan(['Day 1', None, 'Day 2'], ['1', None, '2'])).data
        self.assertEqual(len(data), 2)

    def test_a_row_without_a_team_keeps_its_row_and_has_no_unique_team_code(self):
        data = self.run_tool(plan(['Day 1', 'Day 2'], ['1', None])).data
        self.assertEqual(len(data), 2)
        self.assertTrue(pd.isna(data['Team Code'].iloc[1]))
        self.assertTrue(pd.isna(data['unique_team_code'].iloc[1]))

    def test_numbers_in_the_cells_are_read(self):
        data = self.run_tool(plan([1, 2.0, 3], [5, 6.0, 7])).data
        self.assertEqual(data['Day of Activity'].tolist(), ['Day 1', 'Day 2', 'Day 3'])
        self.assertEqual(data['Team Code'].tolist(), ['005', '006', '007'])

    def test_the_file_that_was_uploaded_is_not_changed(self):
        original = plan()
        before = original.copy(deep=True)
        self.run_tool(original)
        pd.testing.assert_frame_equal(original, before)

    def test_other_columns_are_kept_and_no_audit_columns_are_added(self):
        data = self.run_tool().data
        self.assertEqual(list(data.columns), list(plan().columns) + ['unique_team_code'])

    def test_an_existing_unique_team_code_column_is_replaced(self):
        data = self.run_tool(plan(unique_team_code=['old'] * 4)).data
        self.assertNotIn('old', data['unique_team_code'].tolist())

    def test_without_lga_and_ward_there_is_no_unique_team_code(self):
        data = self.run_tool(plan().drop(columns=['LGA', 'Ward'])).data
        self.assertNotIn('unique_team_code', data.columns)

    def test_a_standardized_file_standardizes_to_itself(self):
        once = self.run_tool(day_col='Day of Activity', team_col='Team Code').data
        twice = self.run_tool(once.drop(columns=['unique_team_code']), day_col='Day of Activity', team_col='Team Code').data
        pd.testing.assert_frame_equal(once.reset_index(drop=True), twice.reset_index(drop=True))

    def test_codes_written_together_get_a_row_each(self):
        data = self.run_tool(plan(teams=['1', '123587', '3', '4'])).data
        self.assertEqual(data['Team Code'].tolist(), ['001', '123', '587', '003', '004'])
        self.assertEqual(data['unique_team_code'].tolist()[1:3], ['Dala_Gwale_123', 'Dala_Gwale_587'])

    def test_codes_written_together_stay_in_one_cell_without_splitting_rows(self):
        data = self.run_tool(plan(teams=['1', '123587', '3', '4']), split_teams=False).data
        self.assertEqual(data['Team Code'].tolist(), ['001', '123;587', '003', '004'])

    def test_a_code_that_cannot_be_split_is_kept_as_written_and_does_not_stop_the_run(self):
        result = self.run_tool(plan(teams=['12', '99999', '7', '15']))
        self.assertEqual(result.data['Team Code'].tolist(), ['012', '99999', '007', '015'])
        self.assertEqual(result.review['Source Row'].tolist(), [3])
        self.assertEqual(result.review['QC Code'].tolist(), ['team_code_too_large'])

    def test_the_review_holds_the_rows_as_uploaded(self):
        data = plan(['Day 1', 'TBD', 'Day 2', 'Day 3'], ['1', 'a/b', '3', None])
        review = self.run_tool(data).review
        self.assertEqual(review['Source Row'].tolist(), [3, 5])                 # the header is row 1 of the upload
        self.assertEqual(review['Day of Activity'].tolist(), ['TBD', 'Day 3'])    # untouched
        self.assertEqual(review['Team Code'].iloc[0], 'a/b')
        self.assertTrue(pd.isna(review['Team Code'].iloc[1]))
        self.assertTrue(pd.isna(review['Day of Activity (standardized)'].iloc[0]))
        self.assertEqual(review['Day of Activity (standardized)'].iloc[1], 'Day 3')
        self.assertEqual(review['Team Code (standardized)'].iloc[0], '00a;00b')
        self.assertTrue(pd.isna(review['Team Code (standardized)'].iloc[1]))
        self.assertIn('no day number', review['QC Issue'].iloc[0])
        self.assertIn('not a number', review['QC Issue'].iloc[0])
        self.assertEqual(review['QC Code'].iloc[0], 'no_day_number;team_code_not_number;team_code_not_number')

    def test_the_review_columns_are_the_same_when_every_row_is_fine(self):
        clean = self.run_tool(plan(teams=['1', '2', '3', '4'])).review
        dirty = self.run_tool(plan(teams=['1', '2', '3', '12345'])).review
        self.assertEqual(len(clean), 0)
        self.assertEqual(list(clean.columns), list(dirty.columns))
        self.assertEqual(list(clean.columns)[:3], ['Source Row', 'QC Issue', 'QC Code'])

    def test_rows_with_nothing_are_left_out_of_the_standardized_rows_but_not_lost(self):
        result = self.run_tool(plan(['Day 1', None, 'Day 2'], ['1', None, '2']))
        self.assertEqual(len(result.data), 2)
        self.assertEqual(result.review['Source Row'].tolist(), [3])
        self.assertEqual(result.review['QC Code'].tolist(), ['left_out'])

    def test_every_row_of_the_upload_is_in_the_standardized_rows_or_the_review(self):
        data = plan(['Day 1', None, 'TBD', 'Day 4'], ['1', None, '3', 'x'])
        result = self.run_tool(data)
        reviewed = set(result.review['Source Row'])
        standardized_rows = len(result.data)
        self.assertEqual(standardized_rows, 3)
        self.assertIn(3, reviewed)                                               # the one with nothing

    def test_a_suffixed_code_is_standardized_without_a_review(self):
        result = self.run_tool(plan(teams=['12', '099B', '7', '15']))
        self.assertEqual(result.data['Team Code'].tolist(), ['012', '099', '007', '015'])
        self.assertEqual(len(result.review), 0)

    def test_whole_decimals_are_standardized_as_integers(self):
        result = self.run_tool(plan(['Day 1', 'Day 2.0', 'Day 3', 'Day 4'], ['12.0', '5.0', '4.00', 6.0]))
        self.assertEqual(result.data['Team Code'].tolist(), ['012', '005', '004', '006'])
        self.assertEqual(result.data['unique_team_code'].tolist()[:2], ['Dala_Gwale_012', 'Dala_Gwale_005'])
        self.assertEqual(len(result.review), 0)

    def test_zeros_are_not_turned_into_day_0_or_team_000(self):
        result = self.run_tool(plan(['0', 'Day 1', 0, '3'], ['0', '0.0', '12', 0.0]))
        self.assertNotIn('Day 0', result.data['Day of Activity'].tolist())
        self.assertNotIn('000', result.data['Team Code'].tolist())
        self.assertEqual(len(result.data), 3)                                    # the row with 0 and 0 is left out
        self.assertEqual(result.data['Team Code'].isna().tolist(), [True, False, True])
        self.assertEqual(result.data['Team Code'].dropna().tolist(), ['012'])
        self.assertEqual(result.data['Day of Activity'].isna().tolist(), [False, True, False])
        self.assertEqual(sorted(result.review['QC Code'].tolist()), ['left_out', 'no_day', 'no_team', 'no_team'])

    def test_a_plan_with_split_codes_has_nothing_to_review_for_them(self):
        result = self.run_tool(plan(teams=['1', '123587', '3', '4']))
        self.assertEqual(len(result.review), 0)
        self.assertIn('123', result.data['Team Code'].tolist())
        self.assertIn('587', result.data['Team Code'].tolist())


class TheRoute(unittest.TestCase):
    def test_the_route_is_registered_in_dip_py_with_the_checks_in_front(self):
        source = (PACKAGE / 'apps' / 'planfeld' / 'dip.py').read_text(encoding='utf-8')
        self.assertIn("@router.post('/microplan/standardize'", source)
        self.assertIn("sheet_name='Standardized'", source)
        self.assertIn("sheet_name='QC Review'", source)
        self.assertIn('standardize_checks.validate_input', source)
        self.assertLess(source.index('standardize_checks.validate_input'), source.index('run_heavy(standardize_dip'))

    def test_the_job_tracker_logs_the_route_under_its_own_tool(self):
        source = (PACKAGE / 'job_tracker' / 'middleware.py').read_text(encoding='utf-8')
        self.assertIn("('POST', '/microplan/standardize'): ('microplan-standardize'", source)


if __name__ == '__main__':
    unittest.main()
