"""Tests for the track reading and Tracks compiler data checks (toolbox/dataops/tracks.py).

Run from the repo root:  python -m unittest tests.test_dataops_tracks -v
Pandas only (no geopandas here): the reader's own filter, `_keep_valid_tracks`, is lifted out of
tracks_manager/preprocess.py and run on plain DataFrames with a stand-in column lookup, so what it records for the
checks is tested for real.
"""
import ast
import asyncio
import re
import unittest
from types import SimpleNamespace

import numpy as np
import pandas as pd
from starlette.responses import PlainTextResponse

from tests import test_reliability as base  # noqa: F401  (throwaway DB, puts the package on sys.path)
from tests.test_reliability import asgi_call, latest_job, make_app
from tests.test_h7_routes import PACKAGE

from toolbox.errors import DataContractError
from toolbox.exceptions import NotFoundError
from toolbox.dataops import tracks as checks
from toolbox.dataops.checks import Report


def find_column(frame, name):
    """Like toolbox.tools.find_column on a tidy file: the column that is the name, ignoring case and punctuation."""
    wanted = re.sub(r'[\W_]+', '', name).lower()
    for column in frame.columns:
        if re.sub(r'[\W_]+', '', str(column)).lower() == wanted:
            return column
    return None


def strict_find_column(frame, col_name, error='raise'):
    found = find_column(frame, col_name)
    if found is None:
        raise NotFoundError('Missing column', f'{col_name} not found in MLoS data')
    return found


def points(n=200, **over):
    data = {
        'Lat': [f'12.{i:04d}' for i in range(n)],
        'Lon': [f'8.{i:04d}' for i in range(n)],
        'Speed mps': ['0.20'] * n,
        'GPS Timestamp': ['03/27/2026 09:15:30'] * n,
        'Track ID': list(range(n)),
    }
    data.update(over)
    return pd.DataFrame(data)


class Crs:
    pass


class Tracks(pd.DataFrame):
    """A table that carries a coordinate system, the way a GeoDataFrame does."""
    _metadata = ['crs']

    @property
    def _constructor(self):
        return Tracks


def tracks(n=200, crs='EPSG:4326', filter_summary=None, **over):
    frame = Tracks(points(n, **over))
    frame.crs = crs
    if filter_summary is not None:
        frame.attrs[checks.FILTER_KEY] = filter_summary
    return frame


def codes(report):
    return [f.code for f in report.findings]


def finding(report, code):
    return next(f for f in report.findings if f.code == code)


# ------------------------------------------------------------------------------------------- the reader's filter

def load_filter():
    """`_keep_valid_tracks` from preprocess.py, executed with the real checks and stand-ins for the rest."""
    source = (PACKAGE / 'tracks_manager/preprocess.py').read_text(encoding='utf-8')
    tree = ast.parse(source)
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == '_keep_valid_tracks')
    namespace = {
        'pd': pd,
        'gpd': SimpleNamespace(GeoDataFrame=pd.DataFrame),
        'CONFIG': {'REGEX': {'COORD_PATTERN': r'\b-?\d+\.\d{2,}([eE][-+]?\d+)?\b'}},
        'find_column': strict_find_column,
        'track_checks': SimpleNamespace(
            FILTER_KEY=checks.FILTER_KEY,
            filter_summary=checks.filter_summary,
            unreadable_timestamps=checks.unreadable_timestamps,
            require_track_columns=checks.require_track_columns),
    }
    exec(compile(ast.Module([node], []), 'preprocess.py', 'exec'), namespace)
    return namespace['_keep_valid_tracks']


class TheReaderRecordsWhatItDropped(unittest.TestCase):
    keep = staticmethod(load_filter())

    def test_a_clean_file_keeps_every_point_and_says_so(self):
        kept = self.keep(points(150), True)
        self.assertEqual(len(kept), 150)
        self.assertEqual(kept.attrs[checks.FILTER_KEY], {'read': 150, 'readable': 150, 'kept': 150, 'filtered': True})

    def test_unreadable_points_are_counted(self):
        lat = [f'12.{i:04d}' for i in range(150)]
        lat[:30] = ['12.3'] * 30          # one decimal: the tool's pattern wants at least two
        kept = self.keep(points(150, Lat=lat), True)
        self.assertEqual(kept.attrs[checks.FILTER_KEY], {'read': 150, 'readable': 120, 'kept': 120, 'filtered': True})

    def test_invalid_tracks_are_counted_as_removed_not_unreadable(self):
        speed = ['0.20'] * 100 + ['2.50'] * 50
        kept = self.keep(points(150, **{'Speed mps': speed}), True)
        self.assertEqual(kept.attrs[checks.FILTER_KEY], {'read': 150, 'readable': 150, 'kept': 100, 'filtered': True})

    def test_nothing_is_removed_when_the_filter_is_off(self):
        speed = ['0.20'] * 100 + ['2.50'] * 50
        kept = self.keep(points(150, **{'Speed mps': speed}), False)
        self.assertEqual(len(kept), 150)
        self.assertEqual(kept.attrs[checks.FILTER_KEY], {'read': 150, 'readable': 150, 'kept': 150, 'filtered': False})

    def test_a_missing_column_is_a_clear_data_error_naming_all_of_them(self):
        with self.assertRaises(DataContractError) as caught:
            self.keep(points(20).drop(columns=['Lat', 'Speed mps']), True)
        self.assertEqual(caught.exception.code, 'missing_track_columns')
        self.assertIn("latitude ('lat'), speed ('speed mps')", caught.exception.message)

    def test_the_timestamp_is_only_needed_when_filtering(self):
        data = points(20).drop(columns=['GPS Timestamp'])
        self.assertEqual(len(self.keep(data, False)), 20)
        with self.assertRaises(DataContractError) as caught:
            self.keep(data, True)
        self.assertIn("timestamp ('gps timestamp')", caught.exception.message)

    def test_times_in_another_form_are_a_clear_data_error(self):
        with self.assertRaises(DataContractError) as caught:
            self.keep(points(20, **{'GPS Timestamp': ['2026-03-27 09:15:30'] * 20}), True)
        self.assertEqual(caught.exception.code, 'unreadable_timestamps')
        self.assertIn("'GPS Timestamp'", caught.exception.message)
        self.assertIn('03/27/2026 09:15:30', caught.exception.message)

    def test_the_reader_makes_the_same_calls_the_check_assumes(self):
        source = (PACKAGE / 'tracks_manager/preprocess.py').read_text(encoding='utf-8')
        for name in ('lat', 'lon', 'speed mps'):
            self.assertIn(f"'{name}'", source)
        self.assertIn("'gps timestamp'", source)
        self.assertEqual([name for _, name in checks.REQUIRED + (checks.TIMESTAMP,)], ['lat', 'lon', 'speed mps', 'gps timestamp'])
        self.assertIn('find_column=find_column', source)       # the reader hands the check its own lookup


class RequiredColumns(unittest.TestCase):
    def test_all_present_is_fine(self):
        checks.require_track_columns(points(5), True, find_column=find_column)

    def test_the_message_changes_with_the_filter(self):
        with self.assertRaises(DataContractError) as caught:
            checks.require_track_columns(points(5).drop(columns=['Lon']), False, find_column=find_column)
        self.assertNotIn('GPS Timestamp', caught.exception.message)
        self.assertIn("column. Every track point needs", caught.exception.message)

    def test_the_readers_own_lookup_is_the_one_asked(self):
        asked = []

        def lookup(frame, col_name):
            asked.append(col_name)
            return find_column(frame, col_name)

        checks.require_track_columns(points(5), True, find_column=lookup)
        self.assertEqual(asked, ['lat', 'lon', 'speed mps', 'gps timestamp'])

    def test_a_lookup_that_raises_not_found_counts_as_missing(self):
        def raising(frame, col_name):
            if find_column(frame, col_name) is None:
                raise NotFoundError('Missing column', f'{col_name} not found')
            return find_column(frame, col_name)

        with self.assertRaises(DataContractError) as caught:
            checks.require_track_columns(points(5).drop(columns=['Lon']), True, find_column=raising)
        self.assertEqual(caught.exception.details['missing'], ['lon'])

    def test_any_other_error_from_the_lookup_is_not_hidden(self):
        def broken(frame, col_name):
            raise KeyError('THRESHOLDS')

        with self.assertRaises(KeyError):
            checks.require_track_columns(points(5), True, find_column=broken)


# ------------------------------------------------------------------------------------------------ compiler input

class InputThatStopsTheRun(unittest.TestCase):
    def refusal(self, *args, **kwargs):
        with self.assertRaises(DataContractError) as caught:
            checks.validate_input(*args, **kwargs)
        return caught.exception

    def test_a_file_with_no_points_left_is_refused(self):
        error = self.refusal(tracks(0), None, True)
        self.assertEqual(error.code, 'no_valid_tracks')

    def test_when_nothing_could_be_read_the_message_says_so(self):
        summary = checks.filter_summary(5000, 0, 0, True)
        error = self.refusal(tracks(0, filter_summary=summary), None, True)
        self.assertIn('the file had 5,000', error.message)
        self.assertIn('at least two decimal places', error.message)

    def test_when_the_filter_removed_everything_the_message_says_so(self):
        summary = checks.filter_summary(5000, 4800, 0, True)
        error = self.refusal(tracks(0, filter_summary=summary), None, True)
        self.assertIn('every readable point was removed as invalid', error.message)
        self.assertIn("switch off 'remove invalid tracks'", error.message)

    def test_when_the_filter_was_off_only_the_readability_can_be_the_cause(self):
        summary = checks.filter_summary(5000, 0, 0, False)
        error = self.refusal(tracks(0, filter_summary=summary), None, False)
        self.assertNotIn('removed as invalid', error.message)

    def test_an_empty_file_with_no_record_of_why_still_gets_a_message(self):
        error = self.refusal(tracks(0), None, True)
        self.assertIn('No usable track points are left', error.message)

    def test_no_coordinate_system_is_refused_when_clipping_to_states(self):
        error = self.refusal(tracks(crs=None), [SimpleNamespace(value='Kano')], True)
        self.assertEqual(error.code, 'missing_crs')
        self.assertIn('cannot be clipped to a state without one', error.message)


class InputWarnings(unittest.TestCase):
    def test_clean_input_has_no_findings(self):
        report = checks.validate_input(tracks(), None, True)
        self.assertEqual(report.findings, [])
        self.assertEqual(report.headers(), {})

    def test_no_coordinate_system_is_only_a_warning_when_nothing_is_clipped(self):
        found = finding(checks.validate_input(tracks(crs=None), None, True), 'missing_crs')
        self.assertFalse(found.fatal)
        self.assertNotIn('clipped', found.message)

    def test_many_unreadable_points_are_flagged(self):
        summary = checks.filter_summary(1000, 700, 700, True)
        found = finding(checks.validate_input(tracks(filter_summary=summary), None, True), 'unreadable_track_points')
        self.assertEqual(found.details['unreadable'], 300)
        self.assertIn('30% of the track points (300 of 1,000)', found.message)
        self.assertFalse(found.fatal)

    def test_a_few_unreadable_points_are_not(self):
        summary = checks.filter_summary(1000, 980, 980, True)
        self.assertEqual(checks.validate_input(tracks(filter_summary=summary), None, True).findings, [])

    def test_most_points_removed_as_invalid_is_flagged(self):
        summary = checks.filter_summary(1000, 1000, 300, True)
        found = finding(checks.validate_input(tracks(filter_summary=summary), None, True), 'most_tracks_removed')
        self.assertEqual(found.details['removed'], 700)
        self.assertIn("switch off 'remove invalid tracks'", found.message)

    def test_removal_is_not_flagged_when_the_filter_was_off(self):
        summary = checks.filter_summary(1000, 1000, 1000, False)
        self.assertEqual(checks.validate_input(tracks(filter_summary=summary), None, False).findings, [])

    def test_a_small_file_is_too_small_to_judge(self):
        summary = checks.filter_summary(40, 10, 5, True)
        self.assertEqual(checks.validate_input(tracks(filter_summary=summary), None, True).findings, [])

    def test_a_table_the_reader_did_not_touch_has_no_filter_findings(self):
        self.assertEqual(checks.validate_input(tracks(), None, True).findings, [])


# ------------------------------------------------------------------------------------------------ compiler output

class OutputWarnings(unittest.TestCase):
    def check(self, read, clipped, states=(SimpleNamespace(value='Kano'),)):
        return checks.check_output(Report('t'), {'read': read, 'clipped': clipped}, states)

    def test_most_tracks_in_the_states_is_normal(self):
        self.assertEqual(self.check(1000, 800).findings, [])

    def test_hardly_any_tracks_in_the_states_is_flagged_by_name(self):
        found = finding(self.check(10_000, 120), 'few_tracks_in_states')
        self.assertFalse(found.fatal)
        self.assertIn('Only 120 of 10,000 tracks (1.2%) fall inside Kano', found.message)
        self.assertEqual(found.details['states'], ['Kano'])

    def test_with_no_states_nothing_is_judged(self):
        self.assertEqual(self.check(10_000, 10_000, states=None).findings, [])
        self.assertEqual(self.check(10_000, 0, states=[]).findings, [])

    def test_a_small_file_is_too_small_to_judge(self):
        self.assertEqual(self.check(50, 0).findings, [])

    def test_states_may_be_plain_text(self):
        self.assertIn('inside Kano, Jigawa', self.check(10_000, 10, states=['Kano', 'Jigawa']).findings[0].message)


class TheCompilerCountsWhatTheCheckReads(unittest.TestCase):
    def test_the_packaging_reports_the_counts_and_the_route_passes_them_on(self):
        source = (PACKAGE / 'apps/aggregators/tracks.py').read_text(encoding='utf-8')
        self.assertIn("counts = {'read': len(tracks), 'clipped': len(tracks)}", source)
        self.assertIn("counts['clipped'] = len(tracks)", source)
        self.assertIn('track_checks.check_output(report, counts, states)', source)
        self.assertIn('track_checks.validate_input, tracks, states, remove_invalid_tracks', source)


class ThroughTheJobTracker(unittest.TestCase):
    def run_app(self, handler):
        return asyncio.run(asgi_call(make_app(handler)))

    def test_warnings_reach_the_response_and_the_job_row(self):
        async def handler(request):
            summary = checks.filter_summary(1000, 1000, 300, True)
            report = checks.validate_input(tracks(filter_summary=summary), None, True)
            return PlainTextResponse('gpkg', headers=report.headers())

        sent, raised = self.run_app(handler)
        self.assertIsNone(raised)
        self.assertIn('most_tracks_removed', dict(sent[0]['headers'])[b'x-data-warning'].decode())
        job = latest_job()
        self.assertEqual(job['status'], 'completed')
        self.assertIn('most_tracks_removed', job['data_warning'])

    def test_a_refusal_is_a_422_filed_as_a_data_contract_problem(self):
        async def handler(request):
            checks.require_track_columns(points(5).drop(columns=['Lat']), True, find_column=find_column)

        sent, raised = self.run_app(handler)
        self.assertIsNone(raised)
        self.assertEqual(sent[0]['status'], 422)
        job = latest_job()
        self.assertEqual((job['status'], job['error_category'], job['error_type']),
                         ('failed', 'data_contract', 'missing_track_columns'))


if __name__ == '__main__':
    unittest.main()
