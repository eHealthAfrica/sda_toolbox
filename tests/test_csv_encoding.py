"""A CSV saved as Windows-1252 must be read, with a warning, not crash the tool.

Found in the live job history: H2H failed eight times in a month with
`UnicodeDecodeError: 'utf-8' codec can't decode byte 0x92`. 0x92 is the curly apostrophe Excel writes when
a file is saved as "CSV" without the UTF-8 option. The chain tested here:
  toolbox.csv_encoding.read_csv falls back to Windows-1252 / Latin-1 -> input_notes records it
  -> dataops Report turns it into a warning -> X-Data-Warning header.

Run from the repo root:  python -m unittest tests.test_csv_encoding -v
"""
import asyncio
import io
import os
import tempfile
import unittest

import pandas as pd
from pandas.errors import ParserError

from tests import test_reliability as base  # noqa: F401  (throwaway DB, puts the package on sys.path)
from tests.test_h7_readers import readers, Upload

from toolbox import input_notes
from toolbox.csv_encoding import read_csv
from toolbox.dataops.checks import ENCODING_CODE, Report, SKIPPED_ROWS_CODE, encoding_finding

APOSTROPHE = '’'
# What Excel writes for "Women's Camp": byte 0x92 is a right single quote in Windows-1252 and invalid in UTF-8.
WINDOWS_1252 = "name,count\nWomen\u2019s Camp,3\nMarket,4\n".encode('cp1252')
assert b'\x92' in WINDOWS_1252


def collect(fn):
    """Run fn inside a tracked request and return (result, notes)."""
    token = input_notes.begin()
    try:
        return fn(), input_notes.notes()
    finally:
        input_notes.end(token)


class ReadCsv(unittest.TestCase):
    def test_a_utf8_file_is_read_as_before_with_no_note(self):
        raw = "name,count\nWomen’s Camp,3\n".encode('utf-8')
        data, notes = collect(lambda: read_csv(io.BytesIO(raw), name='a.csv'))
        self.assertEqual(data['name'].tolist(), [f'Women{APOSTROPHE}s Camp'])
        self.assertEqual(notes, [])

    def test_a_windows_1252_file_is_read_and_noted(self):
        data, notes = collect(lambda: read_csv(io.BytesIO(WINDOWS_1252), name='Settlements.csv'))
        self.assertEqual(data['name'].tolist(), [f'Women{APOSTROPHE}s Camp', 'Market'])
        self.assertEqual(data['count'].tolist(), [3, 4])
        self.assertEqual(notes, [{'kind': 'encoding', 'source': 'Settlements.csv', 'encoding': 'cp1252'}])

    def test_a_byte_windows_1252_does_not_define_falls_through_to_latin_1(self):
        raw = b'name,count\nA\x81B,1\n'  # 0x81 is unused in Windows-1252
        data, notes = collect(lambda: read_csv(io.BytesIO(raw), name='odd.csv'))
        self.assertEqual(data['name'].tolist(), ['A\x81B'])
        self.assertEqual([n['encoding'] for n in notes], ['latin-1'])

    def test_the_whole_file_is_read_again_not_just_the_rest(self):
        # The failed UTF-8 attempt consumed the stream; the retry must start from the first byte.
        data, _ = collect(lambda: read_csv(io.BytesIO(WINDOWS_1252), name='x.csv'))
        self.assertEqual(len(data), 2)
        self.assertEqual(list(data.columns), ['name', 'count'])

    def test_a_path_is_read_and_named_by_its_file_name(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'day_two.csv')
            with open(path, 'wb') as handle:
                handle.write(WINDOWS_1252)
            data, notes = collect(lambda: read_csv(path))
        self.assertEqual(len(data), 2)
        self.assertEqual([(n['source'], n['encoding']) for n in notes], [('day_two.csv', 'cp1252')])

    def test_a_utf16_file_is_read_exactly_and_without_a_note(self):
        raw = "name,count\nWomen’s Camp,3\n".encode('utf-16')  # starts with a byte-order mark
        data, notes = collect(lambda: read_csv(io.BytesIO(raw), name='u16.csv'))
        self.assertEqual(data['name'].tolist(), [f'Women{APOSTROPHE}s Camp'])
        self.assertEqual(notes, [])

    def test_pandas_options_are_passed_through(self):
        data, _ = collect(lambda: read_csv(io.BytesIO(WINDOWS_1252), name='x.csv', dtype=str))
        self.assertEqual(data['count'].tolist(), ['3', '4'])
        ragged = io.BytesIO(b'a,b\n1,2\n3,4,5\n6,7\n')
        self.assertEqual(read_csv(ragged, on_bad_lines='skip')['a'].tolist(), [1, 6])

    def test_other_errors_are_raised_unchanged_and_leave_no_note(self):
        def fails():
            return read_csv(io.BytesIO(b'a,b\n1,2\n3,4,5\n'))
        with self.assertRaises(ParserError):
            collect(fails)
        _, notes = collect(lambda: None)
        self.assertEqual(notes, [])

    def test_an_explicit_encoding_is_respected_and_not_retried(self):
        with self.assertRaises(UnicodeDecodeError):
            read_csv(io.BytesIO(WINDOWS_1252), encoding='utf-8')
        data = read_csv(io.BytesIO(WINDOWS_1252), encoding='cp1252')
        self.assertEqual(len(data), 2)

    def test_a_stream_that_cannot_be_rewound_raises_the_original_error(self):
        class OneShot(io.RawIOBase):
            def __init__(self, raw):
                self._buffer = io.BytesIO(raw)

            def readable(self):
                return True

            def seekable(self):
                return False

            def readinto(self, target):
                chunk = self._buffer.read(len(target))
                target[:len(chunk)] = chunk
                return len(chunk)

        with self.assertRaises(UnicodeDecodeError):
            read_csv(io.BufferedReader(OneShot(WINDOWS_1252)))

    def test_outside_a_request_it_only_logs_and_still_reads(self):
        data = read_csv(io.BytesIO(WINDOWS_1252), name='x.csv')
        self.assertEqual(len(data), 2)


class EncodingWarning(unittest.TestCase):
    def setUp(self):
        self.token = input_notes.begin()
        self.addCleanup(input_notes.end, self.token)

    def test_no_note_means_no_warning(self):
        self.assertIsNone(encoding_finding([]))
        self.assertEqual(Report('t').warnings, [])

    def test_one_file_is_named_with_the_encoding_that_was_used(self):
        input_notes.note_encoding('Tracks_32.csv', 'cp1252')
        finding = Report('t').warnings[0]
        self.assertEqual(finding.code, ENCODING_CODE)
        self.assertFalse(finding.fatal)
        self.assertEqual(
            finding.message,
            "'Tracks_32.csv' is not saved as UTF-8, so it was read as Windows-1252. "
            "Check that accented letters and symbols such as apostrophes look right in the result.")

    def test_many_files_are_one_warning(self):
        input_notes.note_encoding('a.csv', 'cp1252')
        input_notes.note_encoding('b.csv', 'cp1252')
        warnings = Report('t').warnings
        self.assertEqual(len(warnings), 1)
        self.assertIn("2 files were not saved as UTF-8 and were read as Windows-1252 (first: 'a.csv')", warnings[0].message)

    def test_the_same_file_read_twice_counts_once(self):
        input_notes.note_encoding('a.csv', 'cp1252')
        input_notes.note_encoding('a.csv', 'cp1252')
        self.assertIn("'a.csv' is not saved as UTF-8", Report('t').warnings[0].message)

    def test_mixed_encodings_name_both(self):
        input_notes.note_encoding('a.csv', 'cp1252')
        input_notes.note_encoding('b.csv', 'latin-1')
        self.assertIn('Windows-1252 or Latin-1', Report('t').warnings[0].message)

    def test_asking_twice_does_not_repeat_it(self):
        input_notes.note_encoding('a.csv', 'cp1252')
        report = Report('t')
        report.warnings
        self.assertEqual([f.code for f in report.warnings], [ENCODING_CODE])

    def test_it_sits_beside_the_skipped_rows_warning(self):
        input_notes.note_encoding('a.csv', 'cp1252')
        input_notes.note_skipped_rows('a.csv', 2, [4])
        self.assertEqual({f.code for f in Report('t').warnings}, {ENCODING_CODE, SKIPPED_ROWS_CODE})

    def test_it_never_makes_a_run_fail(self):
        input_notes.note_encoding('a.csv', 'latin-1')
        report = Report('t')
        self.assertEqual(report.fatal, [])
        report.raise_if_fatal()  # must not raise


class ReaderUsesIt(unittest.TestCase):
    def read(self, upload):
        async def request():
            token = input_notes.begin()
            try:
                data = await readers.ReadTableData(upload, False).read_data()
                return data, input_notes.notes()
            finally:
                input_notes.end(token)
        return asyncio.run(request())

    def test_an_upload_saved_as_windows_1252_is_read_not_crashed(self):
        data, notes = self.read(Upload('Settlements.csv', WINDOWS_1252))
        self.assertEqual(data['name'].tolist(), [f'Women{APOSTROPHE}s Camp', 'Market'])
        self.assertEqual([(n['kind'], n['source'], n['encoding']) for n in notes], [('encoding', 'Settlements.csv', 'cp1252')])

    def test_a_utf8_upload_adds_no_note(self):
        data, notes = self.read(Upload('ok.csv', "name,count\nA,1\n".encode()))
        self.assertEqual(len(data), 1)
        self.assertEqual(notes, [])

    def test_bad_encoding_and_malformed_rows_in_one_file_give_both_notes(self):
        raw = "name,count\nWomen\u2019s,1\nbad,2,3\nok,4\n".encode('cp1252')
        data, notes = self.read(Upload('both.csv', raw))
        self.assertEqual(data['name'].tolist(), [f'Women{APOSTROPHE}s', 'ok'])
        self.assertEqual({n['kind'] for n in notes}, {'encoding', 'skipped_rows'})
        self.assertEqual(sum(1 for n in notes if n['kind'] == 'encoding'), 1)

    def test_the_warning_reaches_the_report(self):
        async def request():
            token = input_notes.begin()
            try:
                await readers.ReadTableData(Upload('Settlements.csv', WINDOWS_1252), False).read_data()
                return Report('h2h').headers()
            finally:
                input_notes.end(token)
        headers = asyncio.run(request())
        self.assertIn("'Settlements.csv' is not saved as UTF-8", headers['X-Data-Warning'])


if __name__ == '__main__':
    unittest.main()
