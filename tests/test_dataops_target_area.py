"""Tests for the Target Area data checks (toolbox/dataops/target_area.py).

Run from the repo root:  python -m unittest tests.test_dataops_target_area -v
Pandas only: a small stand-in for a GeoDataFrame carries the `.geometry.x/.y` and `.crs` the checks read.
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
from toolbox.dataops import target_area as checks
from toolbox.dataops.checks import Report



def SkippedState(state, reason):
    """Stand-in for toolbox.target_area.run_summary.SkippedState (importing it needs the spatial libraries)."""
    return SimpleNamespace(state=state, reason=reason)


GEOGRAPHIC = SimpleNamespace(is_geographic=True)
PROJECTED = SimpleNamespace(is_geographic=False)


class Points(pd.DataFrame):
    """A table with points: `.geometry.x`, `.geometry.y` and `.crs`, like a GeoDataFrame of points."""
    _metadata = ['crs']

    @property
    def _constructor(self):
        return Points

    @property
    def geometry(self):
        return SimpleNamespace(x=self['_x'], y=self['_y'])


def settlements(n=30, crs=GEOGRAPHIC, lon=None, lat=None, **columns):
    data = {
        'unique_code': [f'Kano|Dala|Ward{i % 5}|Place{i}' for i in range(n)],
        '_x': np.linspace(8.4, 8.6, n) if lon is None else lon,
        '_y': np.linspace(11.9, 12.1, n) if lat is None else lat,
    }
    data.update(columns)
    frame = Points(data)
    frame.crs = crs
    return frame


def validate(frame, **kwargs):
    return checks.validate_input(frame, 'unique_code', **kwargs)


def codes(report):
    return [f.code for f in report.findings]


def finding(report, code):
    return next(f for f in report.findings if f.code == code)


class InputThatStopsTheRun(unittest.TestCase):
    def test_an_empty_list_is_refused_with_a_clear_message(self):
        with self.assertRaises(DataContractError) as caught:
            validate(settlements(0))
        self.assertEqual(caught.exception.code, 'empty_master_list')
        self.assertIn('no rows', caught.exception.message)

    def test_a_list_with_no_coordinate_system_is_refused(self):
        with self.assertRaises(DataContractError) as caught:
            validate(settlements(crs=None))
        self.assertEqual(caught.exception.code, 'missing_crs')

    def test_a_list_where_no_settlement_has_a_location_is_refused(self):
        with self.assertRaises(DataContractError) as caught:
            validate(settlements(lat=[np.nan] * 30))
        self.assertEqual(caught.exception.code, 'no_usable_coordinates')
        self.assertIn('latitude and longitude', caught.exception.message)

    def test_a_list_of_origin_points_is_refused(self):
        with self.assertRaises(DataContractError) as caught:
            validate(settlements(lon=[0] * 30, lat=[0] * 30))
        self.assertEqual(caught.exception.code, 'no_usable_coordinates')


class InputWarnings(unittest.TestCase):
    def test_clean_input_has_no_findings(self):
        report = validate(settlements())
        self.assertEqual(report.findings, [])
        self.assertEqual(report.headers(), {})

    def test_some_blank_impossible_and_origin_locations_are_counted_separately(self):
        lon = np.linspace(8.4, 8.6, 30)
        lat = np.linspace(11.9, 12.1, 30)
        lat[0] = np.nan            # blank
        lon[1] = 400               # impossible
        lon[2], lat[2] = 0, 0      # origin
        report = validate(settlements(lon=lon, lat=lat))
        found = finding(report, 'unusable_coordinates')
        self.assertFalse(found.fatal)
        self.assertEqual((found.details['unusable'], found.details['blank'], found.details['impossible'],
                          found.details['origin']), (3, 1, 1, 1))
        self.assertIn('3 of 30', found.message)
        self.assertIn('left out of the Target Area', found.message)

    def test_a_projected_list_is_not_judged_by_degrees(self):
        report = validate(settlements(crs=PROJECTED, lon=np.linspace(500000, 600000, 30), lat=np.linspace(1300000, 1400000, 30)))
        self.assertEqual(report.findings, [])

    def test_blank_unique_codes_are_warned_about(self):
        codes_ = [f'k{i}' for i in range(30)]
        codes_[3] = None
        codes_[4] = '  '
        report = validate(settlements(unique_code=codes_))
        self.assertIn('2 settlement(s) have no value', finding(report, 'missing_unique_codes').message)

    def test_a_built_code_names_the_admin_columns(self):
        codes_ = [f'k{i}' for i in range(30)]
        codes_[0] = None
        report = validate(settlements(unique_code=codes_), unique_code_built=True)
        self.assertIn('state, LGA, ward or settlement name', finding(report, 'missing_unique_codes').message)

    def test_repeated_codes_are_warned_about_and_the_skip_is_mentioned(self):
        codes_ = [f'k{i}' for i in range(30)]
        codes_[5] = codes_[6] = codes_[7] = 'k0'
        found = finding(validate(settlements(unique_code=codes_)), 'duplicate_unique_codes')
        self.assertEqual(found.details['duplicates'], 3)
        self.assertIn('may be skipped', found.message)

    def test_nothing_besides_the_three_refusals_is_fatal(self):
        lat = np.full(30, np.nan)
        lat[0] = 12.0
        report = validate(settlements(lat=lat, unique_code=[None] * 30))
        self.assertEqual(report.fatal, [])
        self.assertEqual(sorted(codes(report)), ['missing_unique_codes', 'unusable_coordinates'])


class PlannedList(unittest.TestCase):
    def check(self, planned):
        return checks.check_planned(Report('t'), planned, 'unique_code')

    def test_no_planned_list_is_fine(self):
        self.assertEqual(self.check(None).findings, [])

    def test_a_clean_planned_list_is_fine(self):
        self.assertEqual(self.check(settlements()).findings, [])

    def test_an_empty_planned_list_is_warned_about_not_refused(self):
        report = self.check(settlements(0))
        self.assertEqual(codes(report), ['empty_planned_list'])
        self.assertFalse(report.findings[0].fatal)

    def test_planned_settlements_without_a_code_are_counted(self):
        codes_ = [f'k{i}' for i in range(10)]
        codes_[0] = None
        report = self.check(settlements(10, unique_code=codes_))
        self.assertIn('1 planned settlement(s) have no value', finding(report, 'planned_missing_codes').message)


def vor(n=30, **over):
    return pd.DataFrame({'unique_code': [f'k{i}' for i in range(n)], **over})


class OutputWarnings(unittest.TestCase):
    def check(self, voronoi=None, gridded=None, **kwargs):
        kwargs.setdefault('rows_expected', 30)
        voronoi = vor() if voronoi is None else voronoi
        gridded = vor(100) if gridded is None else gridded
        return checks.check_output(Report('t'), voronoi, gridded, **kwargs)

    def test_a_complete_result_has_no_findings(self):
        self.assertEqual(self.check().findings, [])

    def test_skipped_states_are_listed(self):
        skipped = [SkippedState('Kano', 'duplicate settlements'), SkippedState('Sokoto', 'no boundary')]
        found = finding(self.check(skipped_states=skipped), 'states_skipped')
        self.assertIn('Kano, Sokoto', found.message)
        self.assertEqual(found.details['skipped'], ['Kano', 'Sokoto'])

    def test_a_long_list_of_skipped_states_is_shortened(self):
        skipped = [SkippedState(f'State{i}', 'x') for i in range(9)]
        message = finding(self.check(skipped_states=skipped), 'states_skipped').message
        self.assertIn('9 state(s)', message)
        self.assertIn('and 3 more', message)

    def test_planned_settlements_not_found_are_counted(self):
        found = finding(self.check(planned_requested=50, planned_matched=20), 'planned_not_found')
        self.assertIn('Only 20 of 50', found.message)
        self.assertIn('30 were not', found.message)

    def test_a_fully_matched_or_missing_planned_count_is_silent(self):
        self.assertEqual(self.check(planned_requested=50, planned_matched=50).findings, [])
        self.assertEqual(self.check(planned_requested=None, planned_matched=None).findings, [])
        self.assertEqual(self.check(planned_requested=0, planned_matched=0).findings, [])

    def test_a_result_with_far_fewer_areas_than_settlements_is_flagged(self):
        found = finding(self.check(voronoi=vor(20), rows_expected=30), 'settlements_missing')
        self.assertIn('20 rows', found.message)
        self.assertIn('10 row(s) were dropped', found.message)

    def test_a_small_loss_is_not_flagged(self):
        self.assertEqual(self.check(voronoi=vor(28), rows_expected=30).findings, [])    # 93% of the settlements

    def test_no_grid_cells_is_flagged(self):
        found = finding(self.check(gridded=vor(0)), 'no_gridded_cells')
        self.assertFalse(found.fatal)

    def test_every_output_finding_is_a_warning(self):
        report = self.check(voronoi=vor(5), gridded=vor(0), skipped_states=[SkippedState('Kano', 'x')],
                            planned_requested=10, planned_matched=0)
        self.assertEqual(report.fatal, [])
        self.assertEqual(sorted(codes(report)),
                         ['no_gridded_cells', 'planned_not_found', 'settlements_missing', 'states_skipped'])

    def test_it_is_safe_to_ask_for_the_headers_twice(self):
        report = self.check(voronoi=vor(5))
        self.assertEqual(report.headers(), report.headers())


class BufferChecks(unittest.TestCase):
    def test_an_empty_list_is_refused(self):
        with self.assertRaises(DataContractError) as caught:
            checks.validate_buffer_input(settlements(0))
        self.assertEqual(caught.exception.code, 'empty_planned_list')

    def test_a_list_with_no_coordinate_system_is_refused(self):
        with self.assertRaises(DataContractError) as caught:
            checks.validate_buffer_input(settlements(crs=None))
        self.assertEqual(caught.exception.code, 'missing_crs')

    def test_a_list_with_no_locations_is_refused(self):
        with self.assertRaises(DataContractError) as caught:
            checks.validate_buffer_input(settlements(lon=[np.nan] * 30))
        self.assertEqual(caught.exception.code, 'no_usable_coordinates')

    def test_some_unusable_locations_say_no_buffer_is_drawn(self):
        lon = np.linspace(8.4, 8.6, 30)
        lon[:4] = np.nan
        found = finding(checks.validate_buffer_input(settlements(lon=lon)), 'unusable_coordinates')
        self.assertIn('4 of 30', found.message)
        self.assertIn('no buffer is drawn', found.message)

    def test_usable_rows_counts_only_the_settlements_that_can_be_drawn(self):
        lon = np.linspace(8.4, 8.6, 30)
        lon[:4] = np.nan
        self.assertEqual(checks.usable_rows(settlements(lon=lon)), 26)
        self.assertEqual(checks.usable_rows(pd.DataFrame({'a': [1, 2]})), 2)   # geometry cannot be judged

    def test_the_output_checks_use_the_planned_rows_with_a_location(self):
        report = checks.check_buffer_output(Report('t'), vor(26), vor(80), rows_expected=26)
        self.assertEqual(report.findings, [])
        report = checks.check_buffer_output(Report('t'), vor(10), vor(0), rows_expected=26)
        self.assertEqual(sorted(codes(report)), ['no_gridded_cells', 'settlements_missing'])


class GeometryThatCannotBeRead(unittest.TestCase):
    def test_a_table_whose_geometry_cannot_be_read_is_not_judged_on_location(self):
        plain = pd.DataFrame({'unique_code': ['a', 'b']})
        self.assertIsNone(checks._coordinates(plain, 'the list', what_happens='x'))
        self.assertEqual(checks.usable_rows(plain), 2)


class ThroughTheJobTracker(unittest.TestCase):
    def run_app(self, handler):
        return asyncio.run(asgi_call(make_app(handler)))

    def test_warnings_reach_the_response_and_the_job_row(self):
        async def handler(request):
            report = validate(settlements(unique_code=[None] * 30))
            checks.check_output(report, vor(5), vor(0), rows_expected=30)
            return PlainTextResponse('zip', headers=report.headers())

        sent, raised = self.run_app(handler)
        self.assertIsNone(raised)
        header = dict(sent[0]['headers'])[b'x-data-warning'].decode()
        self.assertIn('missing_unique_codes', header)
        job = latest_job()
        self.assertEqual(job['status'], 'completed')
        self.assertIn('missing_unique_codes', job['data_warning'])

    def test_a_refusal_is_a_422_filed_as_a_data_contract_problem(self):
        async def handler(request):
            validate(settlements(0))

        sent, raised = self.run_app(handler)
        self.assertIsNone(raised)
        self.assertEqual(sent[0]['status'], 422)
        job = latest_job()
        self.assertEqual((job['status'], job['error_category'], job['error_type']),
                         ('failed', 'data_contract', 'empty_master_list'))


if __name__ == '__main__':
    unittest.main()
