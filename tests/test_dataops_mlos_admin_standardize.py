"""Tests for the MLoS admin-name standardizer data checks (toolbox/dataops/mlos_admin_standardize.py).

Run from the repo root:  python -m unittest tests.test_dataops_mlos_admin_standardize -v
Pandas only (see test_dataops.py): the tool's own column finder is replaced by passing the columns in.
"""
import json
import unittest

import pandas as pd

from tests import test_dataops  # noqa: F401  (puts the package, and the FastAPI stand-in, on the path)
from toolbox.errors import DataContractError
from toolbox.dataops import mlos_admin_standardize as admin

COLUMNS = {'state': 'State', 'lga': 'LGA', 'ward': 'Ward', 'settlement': 'Settlement'}


def mlos(states=('Kano',), lgas=('Gwale', 'Nasarawa'), wards=('Dausayi', 'Kano Road'), per=1):
    rows = [(s, l, w, f'{w} {i}') for s in states for l in lgas for w in wards for i in range(per)]
    return pd.DataFrame(rows, columns=['State', 'LGA', 'Ward', 'Settlement'])


def codes(report):
    return [f.code for f in report.findings]


class Counting(unittest.TestCase):
    def test_counts_unique_states_lgas_and_wards(self):
        self.assertEqual(admin.count_admin_names(mlos(), COLUMNS), {'states': 1, 'lgas': 2, 'wards': 4})

    def test_the_same_lga_or_ward_name_in_another_place_counts_again(self):
        data = mlos(states=('Kano', 'Kaduna'), lgas=('Gwale',), wards=('Central',))
        self.assertEqual(admin.count_admin_names(data, COLUMNS), {'states': 2, 'lgas': 2, 'wards': 2})

    def test_rows_with_blank_parts_are_not_counted_at_that_level(self):
        data = mlos(lgas=('Gwale',), wards=('Dausayi',))
        data.loc[0, 'Ward'] = None
        data.loc[0, 'LGA'] = '   '
        data = pd.concat([data, pd.DataFrame({'State': ['Kano'], 'LGA': ['Gwale'], 'Ward': [None],
                                              'Settlement': ['x']})], ignore_index=True)
        self.assertEqual(admin.count_admin_names(data, COLUMNS), {'states': 1, 'lgas': 1, 'wards': 0})

    def test_names_that_differ_only_in_case_are_different_before_they_are_standardized(self):
        data = mlos(wards=('Dausayi', 'DAUSAYI'))
        self.assertEqual(admin.count_admin_names(data, COLUMNS)['wards'], 4)


class Inputs(unittest.TestCase):
    def test_a_good_file_passes(self):
        self.assertEqual(admin.validate_input(mlos(), COLUMNS).findings, [])

    def test_an_empty_file_is_refused(self):
        with self.assertRaises(DataContractError) as raised:
            admin.validate_input(mlos().iloc[0:0], COLUMNS)
        self.assertEqual(raised.exception.code, 'empty_mlos')

    def test_a_repeated_header_is_refused_and_named(self):
        data = pd.DataFrame([[1, 2, 3, 4, 5]], columns=['State', 'LGA', 'Ward', 'Settlement', 'Ward'])
        with self.assertRaises(DataContractError) as raised:
            admin.validate_input(data, COLUMNS)
        self.assertIn('Ward', raised.exception.message)

    def test_missing_admin_columns_are_refused_and_named(self):
        with self.assertRaises(DataContractError) as raised:
            admin.validate_input(mlos(), {**COLUMNS, 'ward': None, 'lga': None})
        self.assertEqual(raised.exception.code, 'missing_admin_columns')
        self.assertIn('LGA', raised.exception.message)
        self.assertIn('ward', raised.exception.message)

    def test_a_column_of_numbers_is_refused(self):
        data = mlos()
        data['Ward'] = range(len(data))
        with self.assertRaises(DataContractError) as raised:
            admin.validate_input(data, COLUMNS)
        self.assertEqual(raised.exception.code, 'wrong_column_type')

    def test_blank_names_are_a_warning_that_counts_the_rows(self):
        data = mlos()
        data.loc[0, 'Ward'] = None
        data.loc[1, 'State'] = ''
        report = admin.validate_input(data, COLUMNS)
        self.assertEqual(codes(report), ['blank_admin_names'])
        self.assertFalse(report.findings[0].fatal)
        self.assertEqual(report.findings[0].details, {'rows': 2})


class Outputs(unittest.TestCase):
    def report(self):
        return admin.validate_input(mlos(), COLUMNS)

    def test_the_same_counts_and_rows_pass(self):
        counts = {'states': 1, 'lgas': 2, 'wards': 4}
        self.assertEqual(admin.check_output(self.report(), counts, dict(counts), 8, 8).findings, [])

    def test_fewer_wards_is_a_warning_that_names_both_numbers(self):
        report = admin.check_output(self.report(), {'states': 1, 'lgas': 2, 'wards': 415}, {'states': 1, 'lgas': 2, 'wards': 412}, 9, 9)
        self.assertEqual(codes(report), ['admin_names_reduced'])
        finding = report.findings[0]
        self.assertFalse(finding.fatal)
        self.assertIn('wards 412 (was 415)', finding.message)
        self.assertNotIn('LGAs', finding.message)
        self.assertEqual(finding.details, {'wards': {'before': 415, 'after': 412}})

    def test_every_reduced_level_is_named(self):
        report = admin.check_output(self.report(), {'states': 2, 'lgas': 20, 'wards': 400}, {'states': 1, 'lgas': 19, 'wards': 399}, 9, 9)
        message = report.findings[0].message
        for text in ('states 1 (was 2)', 'LGAs 19 (was 20)', 'wards 399 (was 400)'):
            self.assertIn(text, message)

    def test_more_names_than_the_upload_is_not_a_warning(self):
        report = admin.check_output(self.report(), {'states': 1, 'lgas': 2, 'wards': 4}, {'states': 1, 'lgas': 3, 'wards': 5}, 8, 8)
        self.assertEqual(report.findings, [])

    def test_the_reduced_warning_never_stops_a_run(self):
        report = admin.check_output(self.report(), {'states': 1, 'lgas': 2, 'wards': 415}, {'states': 1, 'lgas': 2, 'wards': 1}, 9, 9)
        self.assertEqual(report.fatal, [])
        report.raise_if_fatal()  # does not raise
        self.assertIn('admin_names_reduced', report.headers()['X-Data-Warning'])

    def test_lost_and_gained_rows_are_flagged(self):
        counts = {'states': 1, 'lgas': 2, 'wards': 4}
        self.assertEqual(codes(admin.check_output(self.report(), counts, counts, 8, 6)), ['rows_lost'])
        self.assertEqual(codes(admin.check_output(self.report(), counts, counts, 8, 10)), ['rows_gained'])

    def test_states_with_no_boundary_are_named(self):
        counts = {'states': 2, 'lgas': 2, 'wards': 4}
        report = admin.check_output(self.report(), counts, counts, 8, 8, ['Fct'])
        self.assertEqual(codes(report), ['states_not_in_boundary'])
        self.assertIn('Fct', report.findings[0].message)

    def test_a_long_list_of_states_is_shortened(self):
        counts = {'states': 9, 'lgas': 2, 'wards': 4}
        report = admin.check_output(self.report(), counts, counts, 8, 8, [f'S{i}' for i in range(9)])
        self.assertIn('and 3 more', report.findings[0].message)


class Headers(unittest.TestCase):
    def test_the_summary_is_json_and_carries_both_sides(self):
        before, after = {'states': 1, 'lgas': 2, 'wards': 415}, {'states': 1, 'lgas': 2, 'wards': 412}
        report = admin.check_output(admin.validate_input(mlos(), COLUMNS), before, after, 9, 9)
        headers = admin.response_headers(report, before, after, 9)
        body = json.loads(headers[admin.SUMMARY_HEADER])
        self.assertEqual(body, {'rows': 9, 'input': before, 'output': after, 'states_not_found': []})
        self.assertIn('X-Data-Warning', headers)

    def test_the_summary_names_the_admin_columns_when_given(self):
        counts = {'states': 1, 'lgas': 2, 'wards': 4}
        report = admin.check_output(admin.validate_input(mlos(), COLUMNS), counts, counts, 8, 8)
        body = json.loads(admin.response_headers(report, counts, counts, 8, None, COLUMNS)[admin.SUMMARY_HEADER])
        self.assertEqual(body['columns'], {'state': 'State', 'lga': 'LGA', 'ward': 'Ward'})

    def test_the_columns_are_left_out_when_not_given(self):
        counts = {'states': 1, 'lgas': 2, 'wards': 4}
        self.assertNotIn('columns', admin.summary(counts, counts, 8))

    def test_no_warning_header_when_all_is_well(self):
        counts = {'states': 1, 'lgas': 2, 'wards': 4}
        report = admin.check_output(admin.validate_input(mlos(), COLUMNS), counts, counts, 8, 8)
        self.assertEqual(set(admin.response_headers(report, counts, counts, 8)), {admin.SUMMARY_HEADER})

    def test_headers_are_one_line_of_plain_text(self):
        counts = {'states': 1, 'lgas': 2, 'wards': 4}
        report = admin.check_output(admin.validate_input(mlos(), COLUMNS), counts, counts, 8, 8, ['Akéja'])
        for value in admin.response_headers(report, counts, counts, 8, ['Akéja']).values():
            value.encode('latin-1')
            self.assertNotIn('\n', value)


class StandardizesTheColumnsItWasGiven(unittest.TestCase):
    """standardize_admin_names works on the columns the route matched and checked (find_admin_columns), not on a
    fresh search of its own, which can find other columns or none at all."""

    def setUp(self):
        try:
            from toolbox.mlos import admin_boundary  # pulls in the database layer: skipped where that is absent
        except ImportError as exc:
            self.skipTest(f'toolbox.mlos.admin_boundary is not importable here: {exc}')
        self.admin_boundary = admin_boundary

    def test_names_are_matched_in_the_given_columns(self):
        data = pd.DataFrame({'Region': ['Bauchi', 'Bauchi'], 'District': ['Alkalari', 'Gamawa'],
                             'Area': ['Gwaram', 'Kafin Romi']})
        boundary = pd.DataFrame({'statename': ['Bauchi', 'Bauchi'], 'lganame': ['Alkaleri', 'Gamawa'],
                                 'wardname': ['Gwaram', 'Kafin Romi']})
        columns = {'state': 'Region', 'lga': 'District', 'ward': 'Area', 'settlement': None}
        out = self.admin_boundary.standardize_admin_names(data, columns, boundary)
        self.assertEqual(list(out['District']), ['Alkaleri', 'Gamawa'])     # the misspelt LGA takes the boundary's name
        self.assertEqual(list(data['District']), ['Alkalari', 'Gamawa'])    # the upload itself is left as it was

    def test_names_come_out_title_cased_even_where_the_boundary_has_no_match(self):
        # No settlement column (None), as the route allows; the state is never matched, only title-cased.
        data = pd.DataFrame({'State': ['BAUCHI', 'BAUCHI'], 'LGA': ['GAMAWA', 'GAMAWA'],
                             'Ward': ['KAFIN_ROMI', 'NOWHERE_NEAR']})
        boundary = pd.DataFrame({'statename': ['Bauchi'], 'lganame': ['Gamawa'], 'wardname': ['Kafin Romi']})
        columns = {'state': 'State', 'lga': 'LGA', 'ward': 'Ward', 'settlement': None}
        out = self.admin_boundary.standardize_admin_names(data, columns, boundary)
        self.assertEqual(list(out['State']), ['Bauchi', 'Bauchi'])
        self.assertEqual(list(out['LGA']), ['Gamawa', 'Gamawa'])
        self.assertEqual(list(out['Ward']), ['Kafin Romi', 'Nowhere-Near'])  # matched; unmatched but in the same form


class TitleCasesTheAdminColumns(unittest.TestCase):
    """standardize_admin, the first step of every standardization to the boundary."""

    def setUp(self):
        try:
            from toolbox.mlos import AdminColumns
            from toolbox.mlos.validation.update.standardize import standardize_admin
        except ImportError as exc:
            self.skipTest(f'toolbox.mlos is not importable here: {exc}')
        self.admin_columns, self.standardize_admin = AdminColumns, standardize_admin

    def test_title_case_and_hyphens(self):
        data = pd.DataFrame({'s': ['BAUCHI'], 'l': ['gamawa'], 'w': ['kafin_romi'], 'n': ['unguwar sarki']})
        out = self.standardize_admin(data, self.admin_columns('s', 'l', 'w', 'n'))
        self.assertEqual(out.iloc[0].tolist(), ['Bauchi', 'Gamawa', 'Kafin-Romi', 'Unguwar Sarki'])

    def test_a_level_without_a_column_is_skipped(self):
        data = pd.DataFrame({'s': ['KANO'], 'l': ['GWALE'], 'w': ['DAUSAYI']})
        out = self.standardize_admin(data, self.admin_columns('s', 'l', 'w', None))
        self.assertEqual(out.iloc[0].tolist(), ['Kano', 'Gwale', 'Dausayi'])

    def test_a_closing_roman_numeral_stays_in_capitals(self):
        data = pd.DataFrame({'s': ['BAUCHI'], 'l': ['GAMAWA'], 'w': ['KAFIN ROMI IV']})
        self.assertEqual(self.standardize_admin(data, self.admin_columns('s', 'l', 'w'))['w'].tolist(), ['Kafin Romi IV'])

    def test_codes_and_blanks_are_kept(self):
        numeric = pd.DataFrame({'s': ['KANO'], 'l': ['GWALE'], 'w': [101]})
        self.assertEqual(self.standardize_admin(numeric, self.admin_columns('s', 'l', 'w'))['w'].tolist(), [101])
        mixed = pd.DataFrame({'s': ['KANO'] * 3, 'l': ['GWALE', None, 'GWALE'], 'w': ['DAUSAYI', 7, None]})
        out = self.standardize_admin(mixed, self.admin_columns('s', 'l', 'w'))
        self.assertEqual(out['w'].tolist()[:2], ['Dausayi', 7])
        self.assertTrue(pd.isna(out['w'].iloc[2]) and pd.isna(out['l'].iloc[1]))


class NumberedNames(unittest.TestCase):
    """Ward names that end in a number, written in figures in one place and in Roman numerals in the other. Matched
    at the ward cutoff (90), with the state and LGA in front, as standardize_admin_records_to_boundary does."""

    WARDS = ['Bauchi*Gamawa*Kafin Romi 1', 'Bauchi*Gamawa*Kafin Romi 2', 'Bauchi*Gamawa*Kafin Romi 3',
             'Bauchi*Gamawa*Udubo II', 'Bauchi*Gamawa*Ward C', 'Bauchi*Gamawa*Ward D', 'Bauchi*Gamawa*Gwale']

    def setUp(self):
        try:
            from toolbox.mlos.validation.update.standardize import compare_admin_data_ii
        except ImportError as exc:
            self.skipTest(f'toolbox.mlos is not importable here: {exc}')
        self.match = lambda ward: compare_admin_data_ii(f'Bauchi*Gamawa*{ward}', self.WARDS, 90).split('*')[-1]

    def test_roman_numerals_and_figures_match_the_same_number(self):
        for ward, expected in (('Kafin Romi I', 'Kafin Romi 1'), ('Kafin Romi II', 'Kafin Romi 2'),
                               ('Kafin Romi III', 'Kafin Romi 3'), ('kafin-romi ii', 'Kafin Romi 2'),
                               ('Kafin Romi 03', 'Kafin Romi 3'), ('Udubo 2', 'Udubo II')):
            self.assertEqual(self.match(ward), expected, ward)

    def test_a_number_the_boundary_does_not_have_is_left_as_it_is(self):
        # Kafin Romi 1, 2 and 3 all score the same against these; without the rule the first one listed won.
        self.assertEqual(self.match('Kafin Romi IV'), 'Kafin Romi IV')
        self.assertEqual(self.match('Kafin Romi 4'), 'Kafin Romi 4')
        self.assertEqual(self.match('Udubo 1'), 'Udubo 1')

    def test_a_name_without_a_number_never_takes_one(self):
        self.assertEqual(self.match('Udubo'), 'Udubo')                 # not Udubo II, the only Udubo there is
        self.assertEqual(self.match('Kafin Romi'), 'Kafin Romi')       # not one of Kafin Romi 1, 2 or 3
        self.assertEqual(self.match('Gwalee'), 'Gwale')                # unnumbered to unnumbered still matches

    def test_letters_and_plain_names_match_as_before(self):
        self.assertEqual(self.match('Ward C'), 'Ward C')               # C and D are letters, not 100 and 500
        self.assertEqual(self.match('Ward D'), 'Ward D')
        self.assertEqual(self.match('Gwalee'), 'Gwale')
        self.assertEqual(self.match('Kafn Romi 2'), 'Kafin Romi 2')


if __name__ == '__main__':
    unittest.main()
