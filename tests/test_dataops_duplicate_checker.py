"""Tests for the duplicate checker data checks (toolbox/dataops/duplicate_checker.py).

Run from the repo root:  python -m unittest tests.test_dataops_duplicate_checker -v
Pandas only: the tool's own column lookups (GeomColumns, get_admin_col, which need the spatial libraries) are
replaced by `find_geom_cols` and `find_admin_cols`, the way the MLoS QC checks are tested.
"""
import asyncio
import unittest
from types import SimpleNamespace

import numpy as np
import pandas as pd
from starlette.responses import PlainTextResponse

from tests import test_reliability as base  # noqa: F401  (throwaway DB, puts the package on sys.path)
from tests.test_reliability import asgi_call, latest_job, make_app

from toolbox.errors import DataContractError
from toolbox.dataops import duplicate_checker as checks
from toolbox.dataops.checks import Report


def geom(latitude='lat', longitude='lon'):
    return lambda data: SimpleNamespace(latitude=latitude, longitude=longitude)


def admin(lga='lga', ward='ward'):
    return lambda data: (lga, ward)


def settlements(n=30, **over):
    data = {
        'unique_code': [f'Kano_Dala_Ward{i % 5}_Place{i}' for i in range(n)],
        'lga': ['Dala'] * n,
        'ward': [f'Ward{i % 5}' for i in range(n)],
        'lat': np.linspace(11.9, 12.1, n),
        'lon': np.linspace(8.4, 8.6, n),
    }
    data.update(over)
    return pd.DataFrame(data)


def validate(data, **kwargs):
    kwargs.setdefault('find_geom_cols', geom())
    kwargs.setdefault('find_admin_cols', admin())
    return checks.validate_input(data, 'unique_code', **kwargs)


def codes(report):
    return [f.code for f in report.findings]


def finding(report, code):
    return next(f for f in report.findings if f.code == code)


class InputThatStopsTheRun(unittest.TestCase):
    def test_an_empty_file_is_refused_with_a_clear_message(self):
        with self.assertRaises(DataContractError) as caught:
            validate(settlements(0))
        self.assertEqual(caught.exception.code, 'empty_settlements')

    def test_a_threshold_above_100_is_refused(self):
        with self.assertRaises(DataContractError) as caught:
            validate(settlements(), threshold=120)
        self.assertEqual(caught.exception.code, 'invalid_threshold')
        self.assertIn('between 1 and 100', caught.exception.message)

    def test_a_negative_threshold_is_refused(self):
        with self.assertRaises(DataContractError) as caught:
            validate(settlements(), threshold=-5)
        self.assertEqual(caught.exception.code, 'invalid_threshold')

    def test_a_threshold_of_zero_means_the_default_and_is_fine(self):
        self.assertEqual(validate(settlements(), threshold=0).findings, [])
        self.assertEqual(validate(settlements(), threshold=None).findings, [])
        self.assertEqual(validate(settlements(), threshold=92).findings, [])

    def test_a_blank_code_in_a_ward_with_others_is_refused(self):
        codes_ = settlements()['unique_code'].tolist()
        codes_[3] = None
        with self.assertRaises(DataContractError) as caught:
            validate(settlements(unique_code=codes_))
        self.assertEqual(caught.exception.code, 'unusable_unique_codes')
        self.assertIn('1 settlement(s)', caught.exception.message)

    def test_a_number_in_the_code_column_is_refused_too(self):
        codes_ = settlements()['unique_code'].tolist()
        codes_[3] = 12345
        with self.assertRaises(DataContractError) as caught:
            validate(settlements(unique_code=codes_))
        self.assertEqual(caught.exception.code, 'unusable_unique_codes')

    def test_a_built_code_names_the_admin_columns(self):
        codes_ = settlements()['unique_code'].tolist()
        codes_[0] = np.nan
        with self.assertRaises(DataContractError) as caught:
            validate(settlements(unique_code=codes_), unique_code_built=True)
        self.assertIn('state, LGA, ward or settlement name', caught.exception.message)

    def test_no_coordinate_columns_is_refused(self):
        with self.assertRaises(DataContractError) as caught:
            validate(settlements(), find_geom_cols=geom('latitude', 'longitude'))
        self.assertEqual(caught.exception.code, 'no_coordinate_columns')

    def test_a_coordinate_finder_that_raises_is_refused_not_crashed(self):
        def failing(data):
            raise ValueError('text in the column')
        with self.assertRaises(DataContractError) as caught:
            validate(settlements(), find_geom_cols=failing)
        self.assertEqual(caught.exception.code, 'no_coordinate_columns')


class InputWarnings(unittest.TestCase):
    def test_clean_input_has_no_findings(self):
        report = validate(settlements())
        self.assertEqual(report.findings, [])
        self.assertEqual(report.headers(), {})

    def test_a_blank_code_alone_in_its_ward_is_only_a_warning(self):
        data = settlements()
        data.loc[0, 'ward'] = 'Alone'
        data.loc[0, 'unique_code'] = None
        report = validate(data)
        self.assertEqual(report.fatal, [])
        self.assertIn('not checked for duplicates', finding(report, 'missing_unique_codes').message)

    def test_when_the_wards_cannot_be_found_a_blank_code_is_refused_to_be_safe(self):
        def no_admin(data):
            raise KeyError('lga')
        codes_ = settlements()['unique_code'].tolist()
        codes_[3] = None
        with self.assertRaises(DataContractError):
            validate(settlements(unique_code=codes_), find_admin_cols=no_admin)

    def test_unusable_coordinates_are_counted_and_the_effect_is_explained(self):
        lat = np.linspace(11.9, 12.1, 30)
        lon = np.linspace(8.4, 8.6, 30)
        lat[0] = np.nan
        lon[1] = 400
        lat[2], lon[2] = 0, 0
        found = finding(validate(settlements(lat=lat, lon=lon)), 'unusable_coordinates')
        self.assertFalse(found.fatal)
        self.assertEqual((found.details['unusable'], found.details['blank'], found.details['impossible'],
                          found.details['origin']), (3, 1, 1, 1))
        self.assertIn('no distance', found.message)

    def test_codes_not_in_the_state_lga_ward_settlement_form_are_warned_about(self):
        codes_ = [f'KN-{i}' for i in range(30)]
        found = finding(validate(settlements(unique_code=codes_)), 'unexpected_code_format')
        self.assertEqual(found.details['count'], 30)
        self.assertFalse(found.fatal)

    def test_repeated_codes_are_warned_about(self):
        codes_ = settlements()['unique_code'].tolist()
        codes_[5] = codes_[6] = codes_[0]
        found = finding(validate(settlements(unique_code=codes_)), 'duplicate_unique_codes')
        self.assertEqual(found.details['duplicates'], 2)

    def test_a_very_large_ward_is_warned_about_with_the_number_of_comparisons(self):
        n = 1500       # one ward of 1,500: 1,500 x 1,499 = 2,248,500 comparisons
        data = settlements(n, ward=['Big'] * n, unique_code=[f'Kano_Dala_Big_Place{i}' for i in range(n)])
        found = finding(validate(data), 'very_many_pairs')
        self.assertEqual(found.details['pairs'], 2_248_500)
        self.assertEqual(found.details['largest_ward'], 1500)
        self.assertFalse(found.fatal)

    def test_wards_of_ordinary_size_are_not_warned_about(self):
        n = 300        # 5 wards of 60: 5 x 60 x 59 = 17,700 comparisons
        data = settlements(n, ward=[f'Ward{i % 5}' for i in range(n)],
                           unique_code=[f'Kano_Dala_Ward{i % 5}_Place{i}' for i in range(n)])
        self.assertNotIn('very_many_pairs', codes(validate(data)))

    def test_without_ward_columns_no_pair_estimate_is_made(self):
        def no_admin(data):
            raise KeyError('lga')
        self.assertEqual(validate(settlements(), find_admin_cols=no_admin).findings, [])


def pairs(n=30, distance=1.0):
    return pd.DataFrame({'settlement 1': ['a'] * n, 'settlement 2': ['b'] * n, 'distance': [distance] * n})


class OutputWarnings(unittest.TestCase):
    def check(self, result, rows_in=100):
        return checks.check_output(Report('t'), result, rows_in)

    def test_no_duplicates_found_is_normal(self):
        self.assertEqual(self.check(pd.DataFrame()).findings, [])

    def test_a_reasonable_result_has_no_findings(self):
        self.assertEqual(self.check(pairs(30)).findings, [])

    def test_most_pairs_without_a_distance_is_flagged(self):
        found = finding(self.check(pairs(30, distance=np.nan)), 'pairs_without_distance')
        self.assertEqual(found.details['without_distance'], 30)
        self.assertFalse(found.fatal)

    def test_a_short_list_is_too_small_to_judge_distances(self):
        self.assertEqual(self.check(pairs(10, distance=np.nan)).findings, [])

    def test_more_pairs_than_settlements_is_flagged(self):
        found = finding(self.check(pairs(150), rows_in=100), 'many_pairs')
        self.assertIn('150 potential duplicate pairs were found among 100 settlements', found.message)

    def test_every_output_finding_is_a_warning(self):
        report = self.check(pairs(150, distance=np.nan), rows_in=100)
        self.assertEqual(report.fatal, [])
        self.assertEqual(sorted(codes(report)), ['many_pairs', 'pairs_without_distance'])


class ThroughTheJobTracker(unittest.TestCase):
    def run_app(self, handler):
        return asyncio.run(asgi_call(make_app(handler)))

    def test_warnings_reach_the_response_and_the_job_row(self):
        async def handler(request):
            report = validate(settlements(lat=[np.nan] * 29 + [12.0]))
            return PlainTextResponse('csv', headers=report.headers())

        sent, raised = self.run_app(handler)
        self.assertIsNone(raised)
        self.assertIn('unusable_coordinates', dict(sent[0]['headers'])[b'x-data-warning'].decode())
        job = latest_job()
        self.assertEqual(job['status'], 'completed')
        self.assertIn('unusable_coordinates', job['data_warning'])

    def test_a_refusal_is_a_422_filed_as_a_data_contract_problem(self):
        async def handler(request):
            validate(settlements(), threshold=500)

        sent, raised = self.run_app(handler)
        self.assertIsNone(raised)
        self.assertEqual(sent[0]['status'], 422)
        job = latest_job()
        self.assertEqual((job['status'], job['error_category'], job['error_type']),
                         ('failed', 'data_contract', 'invalid_threshold'))


if __name__ == '__main__':
    unittest.main()
