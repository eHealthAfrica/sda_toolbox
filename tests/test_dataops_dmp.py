"""Tests for the DMP combine data checks (toolbox/dataops/dmp.py).

Run from the repo root:  python -m unittest tests.test_dataops_dmp -v
"""
import io
import unittest
import zipfile

import pandas as pd

from tests import test_dataops  # noqa: F401
from toolbox.errors import DataContractError
from toolbox.dataops import dmp


def make_zip(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    buffer.seek(0)
    return buffer


def codes(report):
    return [f.code for f in report.findings]


class TheArchive(unittest.TestCase):
    def refused(self, file):
        with self.assertRaises(DataContractError) as raised:
            dmp.validate_archive(file)
        return raised.exception

    def test_lga_names_come_from_after_the_dash(self):
        self.assertEqual(dmp.lga_name_of('DMP — Dala.csv'), 'Dala')
        self.assertEqual(dmp.lga_name_of('folder/DMP — Dala.zip.csv'), 'Dala.zip')

    def test_a_good_zip_passes_and_stays_readable(self):
        file = make_zip({'a — Dala.csv': 'x,y\n1,2\n', 'a — Gwale.csv': 'x,y\n1,2\n'})
        self.assertEqual(dmp.validate_archive(file).findings, [])
        self.assertEqual(file.tell(), 0)

    def test_not_a_zip_is_refused(self):
        self.assertEqual(self.refused(io.BytesIO(b'plain text')).code, 'not_a_zip')

    def test_a_zip_without_csvs_is_refused(self):
        self.assertEqual(self.refused(make_zip({'notes.txt': 'x'})).code, 'no_csv_files')

    def test_an_empty_csv_is_refused_and_named(self):
        error = self.refused(make_zip({'a — Dala.csv': 'x\n1\n', 'a — Gwale.csv': ''}))
        self.assertEqual(error.code, 'empty_csv_files')
        self.assertIn('Gwale', error.message)

    def test_repeated_lga_names_warn(self):
        report = dmp.validate_archive(make_zip({'a — Dala.csv': 'x\n1\n', 'b — Dala.csv': 'x\n1\n'}))
        self.assertEqual(codes(report), ['duplicate_sheet_names'])

    def test_forbidden_sheet_characters_are_refused(self):
        error = self.refused(make_zip({'a — Dala/East.csv': 'x\n1\n'}))
        self.assertEqual(error.code, 'invalid_sheet_names')

    def test_long_names_warn_and_clashes_are_counted(self):
        long = 'L' * 31
        report = dmp.validate_archive(make_zip({f'a — {long}1.csv': 'x\n1\n', f'a — {long}2.csv': 'x\n1\n'}))
        self.assertEqual(codes(report), ['long_sheet_names'])
        self.assertEqual(len(report.findings[0].details['clashes']), 1)


class TheSheets(unittest.TestCase):
    def report(self):
        return dmp.validate_archive(make_zip({'a — Dala.csv': 'x\n1\n'}))

    def test_finding_the_day_column(self):
        self.assertEqual(dmp.find_day_column(pd.DataFrame({'Ward': [1], 'Days': [2]})), 'Days')
        self.assertEqual(dmp.find_day_column(pd.DataFrame({'Day of Activity': [1]})), 'Day of Activity')
        self.assertIsNone(dmp.find_day_column(pd.DataFrame({'Day 1': [1], 'Ward': [1]})))

    def test_empty_sheets_and_unexpandable_sheets_are_named(self):
        data = {'Dala': pd.DataFrame({'Days': ['Day 1']}), 'Gwale': pd.DataFrame({'Days': []}),
                'Nasarawa': pd.DataFrame({'Ward': ['W']})}
        columns = {name: dmp.find_day_column(frame) for name, frame in data.items()}
        report = dmp.check_datasets(self.report(), data, expand=True, day_columns=columns, failed=['Dala'])
        self.assertEqual(sorted(codes(report)), ['expand_failed', 'no_day_column_to_expand', 'sheets_without_rows'])

    def test_nothing_to_say_when_not_expanding(self):
        data = {'Dala': pd.DataFrame({'Ward': ['W']})}
        self.assertEqual(dmp.check_datasets(self.report(), data).findings, [])


if __name__ == '__main__':
    unittest.main()
