"""Tests for the coordinate review data checks (toolbox/dataops/coord_review.py).

Run from the repo root:  python -m unittest tests.test_dataops_coord_review -v
Pandas only: the tool's own column lookups (AdminColumns, GeomColumns, which need the spatial libraries) are
replaced by `find_admin_cols` and `find_geom_cols`, the way the other DataOps checks are tested.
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
from toolbox.dataops import coord_review as checks
from toolbox.dataops.checks import Report


def admin(data):
    """Finds columns by their exact names, like AdminColumns.create_by_search on a tidy file."""
    names = {'state': 'state', 'lga': 'lga', 'ward': 'ward', 'settlement': 'settlement'}
    return SimpleNamespace(**{key: (name if name in data.columns else None) for key, name in names.items()})


def geom(data):
    return SimpleNamespace(latitude='lat' if 'lat' in data.columns else None,
                           longitude='lon' if 'lon' in data.columns else None)


def places(n=30, **over):
    data = {
        'state': ['Kano'] * n,
        'lga': ['Dala'] * n,
        'ward': [f'Ward{i % 5}' for i in range(n)],
        'settlement': [f'Place{i}' for i in range(n)],
        'lat': np.linspace(11.9, 12.1, n),
        'lon': np.linspace(8.4, 8.6, n),
    }
    data.update(over)
    return pd.DataFrame(data)


TRACKS = pd.DataFrame({'a': [1, 2, 3]})


def validate(settlements=None, sources=None, tracks=TRACKS, use_osm=False):
    settlements = places() if settlements is None else settlements
    sources = {'Round 1': places(10), 'Round 2': places(10)} if sources is None else sources
    return checks.validate_input(settlements, sources, tracks, use_osm, find_admin_cols=admin, find_geom_cols=geom)


def codes(report):
    return [f.code for f in report.findings]


def finding(report, code):
    return next(f for f in report.findings if f.code == code)


def refusal(**kwargs):
    with unittest.TestCase().assertRaises(DataContractError) as caught:
        validate(**kwargs)
    return caught.exception


class InputThatStopsTheRun(unittest.TestCase):
    def test_an_empty_mlos_is_refused(self):
        self.assertEqual(refusal(settlements=places(0)).code, 'empty_mlos')

    def test_a_workbook_with_no_sheets_is_refused(self):
        error = refusal(sources={})
        self.assertEqual(error.code, 'no_sources')
        self.assertIn('one sheet per source', error.message)

    def test_a_source_sheet_with_no_coordinate_columns_is_refused_by_name(self):
        error = refusal(sources={'Round 1': places(10), 'Notes': places(10).drop(columns=['lat', 'lon'])})
        self.assertEqual(error.code, 'no_coordinate_columns')
        self.assertIn("Source 'Notes'", error.message)
        self.assertNotIn("Source 'Round 1'", error.message)

    def test_a_source_sheet_missing_admin_columns_is_refused_naming_them(self):
        error = refusal(sources={'Round 1': places(10).drop(columns=['ward', 'lga'])})
        self.assertEqual(error.code, 'missing_admin_columns')
        self.assertIn("Source 'Round 1' has no usable LGA, ward columns", error.message)

    def test_an_empty_sheet_is_refused(self):
        error = refusal(sources={'Round 1': places(10), 'Blank': pd.DataFrame()})
        self.assertEqual(error.code, 'unusable_source')
        self.assertIn("Source 'Blank' is empty", error.message)

    def test_every_problem_sheet_is_named_in_one_message(self):
        error = refusal(sources={'A': places(10).drop(columns=['lat']), 'B': places(10).drop(columns=['ward'])})
        self.assertIn("Source 'A'", error.message)
        self.assertIn("Source 'B'", error.message)

    def test_the_mlos_itself_needs_the_columns_too(self):
        error = refusal(settlements=places().drop(columns=['settlement']))
        self.assertEqual(error.code, 'missing_admin_columns')
        self.assertIn('The MLoS file has no usable settlement name column', error.message)

    def test_a_state_column_that_is_not_text_is_refused(self):
        error = refusal(settlements=places(state=[np.nan] * 30))
        self.assertEqual(error.code, 'state_not_text')

    def test_a_coordinate_finder_that_raises_is_refused_not_crashed(self):
        def failing(data):
            raise ValueError('text in the column')
        with self.assertRaises(DataContractError) as caught:
            checks.validate_input(places(), {'A': places(10)}, TRACKS, find_admin_cols=admin, find_geom_cols=failing)
        self.assertEqual(caught.exception.code, 'no_coordinate_columns')


class InputWarnings(unittest.TestCase):
    def test_clean_input_has_no_findings(self):
        report = validate()
        self.assertEqual(report.findings, [])
        self.assertEqual(report.headers(), {})

    def test_unusable_locations_are_counted_per_file(self):
        lat = np.linspace(11.9, 12.1, 10)
        lat[:3] = np.nan
        found = finding(validate(sources={'Round 1': places(10, lat=lat), 'Round 2': places(10)}), 'unusable_coordinates')
        self.assertFalse(found.fatal)
        self.assertEqual(found.details['unusable'], {"'Round 1'": 3})
        self.assertIn("3 in 'Round 1'", found.message)

    def test_impossible_and_origin_locations_count_as_unusable(self):
        lat, lon = np.linspace(11.9, 12.1, 30), np.linspace(8.4, 8.6, 30)
        lon[0] = 400
        lat[1], lon[1] = 0, 0
        found = finding(validate(settlements=places(lat=lat, lon=lon)), 'unusable_coordinates')
        self.assertEqual(found.details['unusable'], {'the MLoS': 2})

    def test_a_sheet_called_mlos_is_warned_about(self):
        found = finding(validate(sources={'MLoS': places(10)}), 'reserved_source_name')
        self.assertFalse(found.fatal)

    def test_a_sheet_called_osm_only_clashes_when_osm_is_used(self):
        self.assertNotIn('reserved_source_name', codes(validate(sources={'osm': places(10)}, use_osm=False)))
        self.assertIn('reserved_source_name', codes(validate(sources={'osm': places(10)}, use_osm=True)))

    def test_an_empty_tracks_file_is_warned_about(self):
        found = finding(validate(tracks=pd.DataFrame()), 'no_tracks')
        self.assertFalse(found.fatal)

    def test_tracks_that_cannot_be_counted_are_not_judged(self):
        self.assertNotIn('no_tracks', codes(validate(tracks=object())))


def reviewed(n=30, matches=None, **attrs):
    data = {'unique_code': [f'k{i}' for i in range(n)]}
    for source, matched in (matches or {}).items():
        data[source] = [f'm{i}' if i < matched else np.nan for i in range(n)]
    frame = pd.DataFrame(data)
    frame.attrs.update(attrs)
    return frame


class OutputWarnings(unittest.TestCase):
    def check(self, result, rows_in=30, sources=('Round 1', 'Round 2')):
        return checks.check_output(Report('t'), result, rows_in, sources)

    def test_a_good_review_has_no_findings(self):
        self.assertEqual(self.check(reviewed(matches={'Round 1': 12, 'Round 2': 3})).findings, [])

    def test_a_source_that_matched_nothing_is_named(self):
        found = finding(self.check(reviewed(matches={'Round 1': 12, 'Round 2': 0})), 'source_no_matches')
        self.assertEqual(found.details['sources'], ['Round 2'])
        self.assertIn("'Round 2'", found.message)

    def test_a_source_missing_from_the_result_counts_as_no_matches(self):
        found = finding(self.check(reviewed(matches={'Round 1': 12})), 'source_no_matches')
        self.assertEqual(found.details['sources'], ['Round 2'])

    def test_fewer_rows_than_the_mlos_is_flagged(self):
        found = finding(self.check(reviewed(28, matches={'Round 1': 5, 'Round 2': 5}), rows_in=30), 'rows_lost')
        self.assertIn('2 row(s) were dropped', found.message)

    def test_wards_not_in_the_boundary_layer_are_listed(self):
        result = reviewed(matches={'Round 1': 5, 'Round 2': 5},
                          ward_coverage={'wards': 12, 'unmatched': ['Kano_Dala_Ward9', 'Kano_Dala_Ward10']})
        found = finding(self.check(result), 'wards_not_found')
        self.assertIn('2 of 12 wards', found.message)
        self.assertIn('Kano_Dala_Ward9', found.message)

    def test_a_long_list_of_unmatched_wards_is_shortened(self):
        result = reviewed(matches={'Round 1': 5, 'Round 2': 5},
                          ward_coverage={'wards': 20, 'unmatched': [f'W{i}' for i in range(9)]})
        self.assertIn('and 3 more', finding(self.check(result), 'wards_not_found').message)

    def test_every_output_finding_is_a_warning(self):
        report = self.check(reviewed(20, matches={'Round 1': 0}, ward_coverage={'wards': 3, 'unmatched': ['x']}))
        self.assertEqual(report.fatal, [])
        self.assertEqual(sorted(codes(report)), ['rows_lost', 'source_no_matches', 'wards_not_found'])

    def test_an_empty_mlos_has_nothing_to_say(self):
        self.assertEqual(self.check(reviewed(0), rows_in=0).findings, [])


class TheReviewRecordsWhatTheCheckReads(unittest.TestCase):
    def test_the_review_leaves_its_ward_coverage_on_the_result(self):
        from tests.test_h7_routes import PACKAGE
        source = (PACKAGE / 'mlos/validation/review/spatial/coordinate_reviewer.py').read_text(encoding='utf-8')
        self.assertIn(f".attrs['{checks.WARD_COVERAGE_KEY}'] = {{'wards': len(analysis_wards), 'unmatched': unmatched_wards}}", source)


class ThroughTheJobTracker(unittest.TestCase):
    def run_app(self, handler):
        return asyncio.run(asgi_call(make_app(handler)))

    def test_warnings_reach_the_response_and_the_job_row(self):
        async def handler(request):
            report = validate(tracks=pd.DataFrame())
            return PlainTextResponse('csv', headers=report.headers())

        sent, raised = self.run_app(handler)
        self.assertIsNone(raised)
        self.assertIn('no_tracks', dict(sent[0]['headers'])[b'x-data-warning'].decode())
        job = latest_job()
        self.assertEqual(job['status'], 'completed')
        self.assertIn('no_tracks', job['data_warning'])

    def test_a_refusal_is_a_422_filed_as_a_data_contract_problem(self):
        async def handler(request):
            validate(sources={})

        sent, raised = self.run_app(handler)
        self.assertIsNone(raised)
        self.assertEqual(sent[0]['status'], 422)
        job = latest_job()
        self.assertEqual((job['status'], job['error_category'], job['error_type']),
                         ('failed', 'data_contract', 'no_sources'))


if __name__ == '__main__':
    unittest.main()
