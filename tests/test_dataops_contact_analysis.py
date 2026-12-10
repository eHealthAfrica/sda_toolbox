"""Tests for the contact analysis data checks (toolbox/dataops/contact_analysis.py).

Run from the repo root:  python -m unittest tests.test_dataops_contact_analysis -v
Pandas only (see test_dataops.py): the tool's own fuzzy column finders are replaced by simple ones.
"""
import types
import unittest

import numpy as np
import pandas as pd

from tests import test_dataops  # noqa: F401  (puts the package, and the FastAPI stand-in, on the path)
from toolbox.errors import DataContractError
from toolbox.dataops import contact_analysis as ca
from toolbox.dataops.checks import Report


def admin_finder(df):
    found = {}
    for field in ca.ADMIN_FIELDS:
        found[field] = next((c for c in df.columns if field in str(c).lower()), None)
    return found


def geom_finder(df):
    lat = next((c for c in df.columns if 'lat' in str(c).lower()), None)
    lon = next((c for c in df.columns if 'lon' in str(c).lower()), None)
    return types.SimpleNamespace(latitude=lat, longitude=lon)


def visitation_finder(df):
    """The tool's rule: a text column whose cells are ALL Visited / Not Yet Visited / Not Visited."""
    for column in df.columns:
        values = df[column]
        if values.isna().any() or not pd.api.types.is_string_dtype(values) and not pd.api.types.is_object_dtype(values):
            continue
        if all(str(v).title() in ca.VISITATION_VALUES for v in values.unique()):
            return column
    return None


def coverage_finder(df):
    return next((c for c in df.columns if 'coverage' in str(c).lower()), None)


FINDERS = {'find_admin_cols': admin_finder, 'find_geom_cols': geom_finder,
           'find_visitation_col': visitation_finder, 'find_coverage_col': coverage_finder}


def settlements(n=10, **over):
    data = {
        'State': ['Kano'] * n,
        'LGA': [f'Lga{i % 3}' for i in range(n)],
        'Ward': [f'Ward{i % 5}' for i in range(n)],
        'Settlement': [f'Settlement{i}' for i in range(n)],
        'Latitude': np.linspace(12.0, 12.1, n),
        'Longitude': np.linspace(8.0, 8.1, n),
    }
    data.update(over)
    return pd.DataFrame(data)


def round_sheet(n=10, **over):
    data = settlements(n)
    data['Visitation'] = ['Visited'] * n
    data['Coverage'] = ['Fully Covered'] * n
    for key, value in over.items():
        data[key] = value
    return data


def codes(report):
    return [f.code for f in report.findings]


def check(baseline, rounds, **kw):
    return ca.validate_input(baseline, rounds, **FINDERS, **kw)


class Inputs(unittest.TestCase):
    def test_good_files_pass_without_findings(self):
        self.assertEqual(check(settlements(), {'R1': round_sheet(), 'R2': round_sheet()}).findings, [])

    def test_an_empty_baseline_is_refused(self):
        with self.assertRaises(DataContractError) as raised:
            check(settlements(0), {'R1': round_sheet()})
        self.assertEqual(raised.exception.code, 'empty_baseline')

    def test_a_workbook_with_no_sheets_is_refused(self):
        with self.assertRaises(DataContractError) as raised:
            check(settlements(), {})
        self.assertEqual(raised.exception.code, 'no_previous_campaigns')

    def test_an_empty_sheet_is_refused_by_name(self):
        with self.assertRaises(DataContractError) as raised:
            check(settlements(), {'R1': round_sheet(), 'Notes': pd.DataFrame()})
        self.assertIn("Sheet 'Notes' is empty", raised.exception.message)

    def test_a_missing_column_names_the_sheet_and_the_column(self):
        for field, column in (('lga', 'LGA'), ('ward', 'Ward'), ('settlement', 'Settlement'), ('state', 'State')):
            with self.assertRaises(DataContractError) as raised:
                check(settlements(), {'R1': round_sheet(), 'R2': round_sheet().drop(columns=column)})
            self.assertEqual(raised.exception.code, 'missing_admin_columns')
            message = raised.exception.message
            self.assertIn("Sheet 'R2'", message)
            self.assertNotIn("Sheet 'R1'", message)
            self.assertIn({'lga': 'LGA', 'ward': 'ward', 'settlement': 'settlement name', 'state': 'state'}[field], message)

    def test_the_baseline_is_named_when_it_is_the_one_missing_a_column(self):
        with self.assertRaises(DataContractError) as raised:
            check(settlements().drop(columns='Ward'), {'R1': round_sheet()})
        self.assertIn('The baseline settlement list has no usable ward column', raised.exception.message)

    def test_every_sheet_with_a_problem_is_named_at_once(self):
        with self.assertRaises(DataContractError) as raised:
            check(settlements().drop(columns='Ward'), {'R1': round_sheet().drop(columns='LGA'), 'R2': round_sheet()})
        self.assertIn('baseline', raised.exception.message)
        self.assertIn("Sheet 'R1'", raised.exception.message)

    def test_a_name_column_of_numbers_is_refused(self):
        with self.assertRaises(DataContractError) as raised:
            check(settlements(), {'R1': round_sheet(Ward=[1, 2, 3, 4, 5, 6, 7, 8, 9, 10])})
        self.assertEqual(raised.exception.code, 'wrong_column_type')
        self.assertIn("'Ward'", raised.exception.message)

    def test_a_state_column_that_is_blank_is_refused(self):
        with self.assertRaises(DataContractError) as raised:
            check(settlements(State=[np.nan] * 10).astype({'State': object}),
                  {'R1': round_sheet(State=[None] * 10)})
        self.assertIn(raised.exception.code, ('no_states', 'wrong_column_type'))


class Warnings(unittest.TestCase):
    def test_a_round_with_a_blank_visitation_cell_is_reported_with_the_reason(self):
        sheet = round_sheet(Visitation=['Visited'] * 9 + [None])
        report = check(settlements(), {'R1': round_sheet(), 'R2': sheet})
        finding = next(f for f in report.findings if f.code == 'visitation_not_detected')
        self.assertEqual(list(finding.details['sheets']), ['R2'])
        self.assertIn('1 blank cell', finding.details['sheets']['R2'])
        self.assertFalse(finding.fatal)

    def test_other_words_in_the_visitation_column_are_named(self):
        sheet = round_sheet(Visitation=['Visited'] * 9 + ['Visited twice'])
        finding = next(f for f in check(settlements(), {'R1': sheet}).findings if f.code == 'visitation_not_detected')
        self.assertIn("also holds 'Visited twice'", finding.details['sheets']['R1'])

    def test_a_round_with_no_visitation_column_at_all_is_reported(self):
        sheet = round_sheet().drop(columns='Visitation')
        finding = next(f for f in check(settlements(), {'R1': sheet}).findings if f.code == 'visitation_not_detected')
        self.assertIn('no column of Visited', finding.details['sheets']['R1'])

    def test_no_coverage_column_is_reported_with_the_sheets(self):
        sheet = round_sheet().drop(columns='Coverage')
        finding = next(f for f in check(settlements(), {'R1': round_sheet(), 'R2': sheet}).findings
                       if f.code == 'coverage_not_detected')
        self.assertEqual(finding.details['sheets'], ['R2'])

    def test_a_sheet_named_baseline_is_reported(self):
        report = check(settlements(), {'Baseline': round_sheet()})
        self.assertIn('reserved_sheet_name', codes(report))

    def test_sheets_without_coordinates_are_reported(self):
        no_coordinates = round_sheet().drop(columns=['Latitude', 'Longitude'])
        finding = next(f for f in check(settlements(), {'R1': no_coordinates}).findings if f.code == 'no_coordinates')
        self.assertEqual(finding.details['sheets'], ["Sheet 'R1'"])

    def test_a_round_in_other_states_than_the_baseline_is_reported(self):
        report = check(settlements(), {'R1': round_sheet(), 'R2': round_sheet(State=['Kaduna'] * 10)})
        finding = next(f for f in report.findings if f.code == 'no_state_overlap')
        self.assertEqual(finding.details['sheets'], ['R2'])

    def test_state_spellings_that_differ_only_in_case_overlap(self):
        report = check(settlements(), {'R1': round_sheet(State=['  KANO '] * 10)})
        self.assertNotIn('no_state_overlap', codes(report))

    def test_warnings_travel_in_the_header(self):
        report = check(settlements(), {'R1': round_sheet().drop(columns='Visitation')})
        self.assertIn('visitation_not_detected', report.headers()['X-Data-Warning'])


def analysis(n=10, **columns):
    """What the analysis returns: the baseline with a column per round, plus contact and coverage."""
    result = settlements(n)
    for name, values in columns.items():
        result[name] = values
    return result


class Output(unittest.TestCase):
    def run_check(self, result, rounds, rows_in=10, covered=None, state='State', report=None):
        report = report or Report(ca.TOOL)
        return ca.check_output(report, result, rows_in, rounds, state, covered)

    def test_a_clean_result_has_no_findings(self):
        result = analysis(R1=['Visited'] * 10, R2=['Visited'] * 5 + ['Not Found'] * 5)
        self.assertEqual(self.run_check(result, ['R1', 'R2']).findings, [])

    def test_rows_lost_or_duplicated_are_reported(self):
        self.assertIn('rows_lost', codes(self.run_check(analysis(9, R1=['Visited'] * 9), ['R1'])))
        self.assertIn('rows_gained', codes(self.run_check(analysis(11, R1=['Visited'] * 11), ['R1'])))

    def test_a_round_that_found_nothing_is_reported(self):
        report = self.run_check(analysis(R1=['Visited'] * 10, R2=['Not Found'] * 10), ['R1', 'R2'])
        finding = next(f for f in report.findings if f.code == 'round_no_matches')
        self.assertEqual(finding.details['rounds'], ['R2'])

    def test_a_round_that_found_very_few_is_reported(self):
        result = analysis(n=50, R1=['Visited'] * 5 + ['Not Found'] * 45)
        finding = next(f for f in self.run_check(result, ['R1'], rows_in=50).findings if f.code == 'round_few_matches')
        self.assertEqual(finding.details['rounds'], [{'round': 'R1', 'found': 5, 'baseline': 50}])

    def test_a_round_is_judged_only_on_the_states_it_covers(self):
        # Half the baseline is in Kaduna, which R1 does not cover: R1 finds all of the Kano half, so it is fine.
        result = analysis(State=['Kano'] * 5 + ['Kaduna'] * 5, R1=['Visited'] * 5 + ['Not Found'] * 5)
        report = self.run_check(result, ['R1'], covered={'R1': {'Kano'}})
        self.assertEqual(report.findings, [])
        # ... but without that, the same result looks like a 50% match, which is above the warning level
        self.assertEqual(self.run_check(result, ['R1']).findings, [])

    def test_a_round_the_input_check_already_reported_is_not_reported_again(self):
        report = Report(ca.TOOL)
        report.add(ca.Finding(ca.VISITATION_FINDING, 'x', False, {'sheets': {'R1': 'why'}}))
        self.run_check(analysis(R1=['Not Found'] * 10), ['R1'], report=report)
        self.assertEqual(codes(report), [ca.VISITATION_FINDING])

    def test_a_round_whose_column_is_missing_from_the_result_is_skipped(self):
        self.assertEqual(self.run_check(analysis(), ['R1']).findings, [])

    def test_round_states_reads_the_states_each_sheet_covers(self):
        state_column, covered = ca.round_states(
            settlements(), {'R1': round_sheet(), 'R2': round_sheet(State=['kaduna', None] * 5)}, find_admin_cols=admin_finder)
        self.assertEqual(state_column, 'State')
        self.assertEqual(covered, {'R1': {'Kano'}, 'R2': {'Kaduna'}})


if __name__ == '__main__':
    unittest.main()
