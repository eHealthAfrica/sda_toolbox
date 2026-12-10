"""Tests for the time spent analysis data checks (toolbox/dataops/timespent.py).

Run from the repo root:  python -m unittest tests.test_dataops_timespent -v
Pandas only (see test_dataops.py): the tool's own fuzzy column finder is replaced by a simple one.
"""
import unittest
from datetime import datetime

import numpy as np
import pandas as pd

from tests import test_dataops  # noqa: F401  (puts the package, and the FastAPI stand-in, on the path)
from toolbox.errors import DataContractError
from toolbox.dataops import timespent as ts
from toolbox.dataops.checks import Report

DAY = datetime(2026, 10, 24)


def find_column(df, name):
    key = name.replace(' ', '').lower()
    return next((c for c in df.columns if str(c).replace(' ', '').lower() == key), None)


def tracks(n=20, **over):
    data = {
        'Team Code': ['KN-A-B-CMP-001'] * (n // 2) + ['KN-A-B-CMP-002'] * (n - n // 2),
        'timestamp': pd.date_range('2026-10-24 08:00', periods=n, freq='10min'),
    }
    data.update(over)
    return pd.DataFrame(data)


def check(data=None, day=DAY, interval=1):
    return ts.validate_input(tracks() if data is None else data, day, interval, find_column=find_column)


def codes(report):
    return [f.code for f in report.findings]


def refused(data=None, day=DAY, interval=1):
    with unittest.TestCase().assertRaises(DataContractError) as raised:
        check(data, day, interval)
    return raised.exception


class Parameters(unittest.TestCase):
    def test_no_date_asked_for_is_none(self):
        self.assertIsNone(ts.parse_date(None))
        self.assertIsNone(ts.parse_date(''))

    def test_iso_dates_are_read(self):
        self.assertEqual(ts.parse_date('2026-10-24'), DAY)
        self.assertEqual(ts.parse_date(DAY), DAY)

    def test_a_date_that_is_not_a_date_is_refused(self):
        with self.assertRaises(DataContractError) as raised:
            ts.parse_date('24/10/2026')
        self.assertEqual(raised.exception.code, 'invalid_date')
        self.assertIn('YYYY-MM-DD', raised.exception.message)

    def test_an_interval_below_one_is_refused(self):
        for interval in (0, -2):
            self.assertEqual(refused(interval=interval).code, 'invalid_interval')


class Inputs(unittest.TestCase):
    def test_good_tracks_pass_without_findings(self):
        self.assertEqual(check().findings, [])

    def test_an_empty_file_is_refused(self):
        self.assertEqual(refused(tracks(0)).code, 'empty_tracks')

    def test_a_missing_timestamp_column_is_refused_and_a_similar_one_named(self):
        error = refused(tracks().rename(columns={'timestamp': 'GPS Timestamp'}))
        self.assertEqual(error.code, 'missing_timestamp')
        self.assertIn("'GPS Timestamp'", error.message)

    def test_a_timestamp_read_as_text_is_refused(self):
        data = tracks()
        data['timestamp'] = data['timestamp'].astype(str)
        self.assertEqual(refused(data).code, 'timestamp_not_datetime')

    def test_a_missing_team_code_column_is_refused(self):
        self.assertEqual(refused(tracks().drop(columns='Team Code')).code, 'missing_team_code')

    def test_a_day_with_no_tracks_is_refused_with_the_range_the_file_has(self):
        error = refused(day=datetime(2026, 11, 2))
        self.assertEqual(error.code, 'no_tracks_on_date')
        self.assertIn('2026-10-24', error.message)

    def test_tracks_with_no_team_code_are_warned_about(self):
        report = check(tracks(**{'Team Code': ['A'] * 15 + [None] * 5}))
        self.assertEqual(codes(report), ['blank_team_codes'])
        self.assertFalse(report.findings[0].fatal)

    def test_a_few_blank_team_codes_are_not_worth_a_warning(self):
        self.assertEqual(check(tracks(100, **{'Team Code': ['A'] * 98 + [None] * 2})).findings, [])


class Output(unittest.TestCase):
    def test_count_teams(self):
        self.assertEqual(ts.count_teams(tracks(), DAY, find_column=find_column), 2)
        self.assertEqual(ts.count_teams(tracks(), datetime(2026, 1, 1), find_column=find_column), 0)

    def test_a_table_that_counts_every_team_is_fine(self):
        table = pd.DataFrame({'timespent': ['<30m', '<1 HR'], 'duration': [1, 1]})
        self.assertEqual(ts.check_output(Report(ts.TOOL), table, 2).findings, [])

    def test_teams_missing_from_the_table_are_reported(self):
        table = pd.DataFrame({'timespent': ['<30m', '<1 HR'], 'duration': [1, 1]})
        report = ts.check_output(Report(ts.TOOL), table, 5)
        self.assertEqual(codes(report), ['teams_not_in_a_band'])
        self.assertIn('3 teams', report.findings[0].message)

    def test_a_chart_cannot_be_added_up_and_is_left_alone(self):
        self.assertEqual(ts.check_output(Report(ts.TOOL), object(), 5).findings, [])


if __name__ == '__main__':
    unittest.main()
