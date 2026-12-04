"""Fixes from re-triaging the failed jobs of the last 90 days (see the Reliability page's "Top causes").

  * mlos-qc: "TypeError: expected string or bytes-like object, got 'NoneType'" from the fuzzy column matcher when a
    column's label was None; and "ValueError: cannot insert unique_code, already exists" when the file already had a
    column of that name that was not accepted as the unique code.
  * every tool: the failed-job detail showed only the innermost three frames, so a crash inside a library
    (pandas, the fuzzy matcher) did not say which of our functions called it.

pandas only: the fuzzy matcher is a small stand-in that fails on a non-text value the way the real one does.
Run from the repo root:  python -m unittest tests.test_h6_triage_fixes -v
"""
import difflib
import importlib.util
import sys
import types
import unittest

import numpy as np
import pandas as pd

from tests import test_reliability as base  # noqa: F401  (puts the package on sys.path)
from tests.test_h7_routes import PACKAGE

from toolbox.exceptions import DataError, NotFoundError
from toolbox.job_tracker import classify


def _score(a, b):
    return int(round(difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio() * 100))


def _text(value):
    if not isinstance(value, str):
        raise TypeError(f"expected string or bytes-like object, got '{type(value).__name__}'")
    return value


def extract_bests(query, choices, limit=5, score_cutoff=0, **_):
    query = _text(query)
    found = [(choice, _score(query, _text(choice))) for choice in choices]
    found = sorted((m for m in found if m[1] >= score_cutoff), key=lambda m: m[1], reverse=True)
    return found[:limit]


def partial_ratio(a, b):
    a, b = _text(a).lower(), _text(b).lower()
    return 100 if a in b or b in a else _score(a, b)


def load(relative, name, extra):
    stubs = {
        'fuzzywuzzy': types.SimpleNamespace(
            process=types.SimpleNamespace(extractBests=extract_bests), fuzz=types.SimpleNamespace(partial_ratio=partial_ratio)),
        'geopandas': types.SimpleNamespace(GeoDataFrame=pd.DataFrame),
        'toolbox.configs': types.SimpleNamespace(CONFIG={'THRESHOLDS': {'OVERALL': 90}}),
        **extra,
    }
    package = types.ModuleType('toolbox.tools')
    package.__path__ = []
    stubs['toolbox.tools'] = package
    saved = {key: sys.modules.get(key) for key in list(stubs) + ['fuzzywuzzy.process', 'fuzzywuzzy.fuzz']}
    try:
        for key, value in stubs.items():
            if not isinstance(value, types.ModuleType):
                holder = types.ModuleType(key)
                holder.__dict__.update(vars(value))
                value = holder
            sys.modules[key] = value
        sys.modules['fuzzywuzzy.process'] = stubs['fuzzywuzzy'].process
        sys.modules['fuzzywuzzy.fuzz'] = stubs['fuzzywuzzy'].fuzz
        spec = importlib.util.spec_from_file_location(name, PACKAGE / relative)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        for key, previous in saved.items():
            if previous is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = previous


mtools = load('mlos/mtools.py', 'h6_mtools', {
    'toolbox.tools.checks': types.SimpleNamespace(count_delimiter=lambda *a, **k: 0),
    'toolbox.tools.filters': types.SimpleNamespace(remove_empty_records=lambda data, *a, **k: data),
})
filters = load('tools/filters.py', 'h6_filters', {})


def mlos():
    return pd.DataFrame({
        'State': ['Kano', 'Kano'], 'LGA': ['Dala', 'Gwale'], 'Ward': ['W1', 'W2'], 'Settlement': ['A', 'B']})


class AdminColumnWithAnUnlabelledColumn(unittest.TestCase):
    def test_a_column_labelled_none_no_longer_stops_the_lookup(self):
        data = mlos()
        data[None] = [1, 2]
        self.assertEqual(mtools.get_admin_col(data, 'state'), 'State')
        self.assertEqual(mtools.get_admin_col(data, 'ward'), 'Ward')

    def test_a_numeric_label_is_skipped_too(self):
        data = mlos()
        data[3] = [1, 2]
        self.assertEqual(mtools.get_admin_col(data, 'lga'), 'LGA')

    def test_a_missing_column_is_still_the_clear_error(self):
        with self.assertRaises(DataError):
            mtools.get_admin_col(mlos().drop(columns='Ward'), 'ward')


class FindColumnWithAnUnlabelledColumn(unittest.TestCase):
    def test_it_finds_the_column_beside_a_column_labelled_none(self):
        data = mlos()
        data[None] = [1, 2]
        self.assertEqual(filters.find_column(data, 'Settlement'), 'Settlement')

    def test_a_missing_column_is_still_not_found(self):
        with self.assertRaises(NotFoundError):
            filters.find_column(mlos(), 'Latitude')

    def test_ignore_adds_the_missing_column_as_before(self):
        data = mlos()
        self.assertIsNone(filters.find_column(data, 'Latitude', 'ignore'))
        self.assertIn('Latitude', data.columns)
        self.assertEqual(data.columns.tolist()[-1], 'Latitude')

    def test_a_name_that_is_not_text_is_not_found_and_adds_nothing(self):
        data = mlos()
        before = data.columns.tolist()
        self.assertIsNone(filters.find_column(data, None, 'ignore'))
        self.assertEqual(data.columns.tolist(), before)
        with self.assertRaises(NotFoundError):
            filters.find_column(data, None)


class ConstructNewUnique(unittest.TestCase):
    def test_an_existing_unique_code_column_is_replaced_not_a_crash(self):
        data = mlos()
        data['unique_code'] = ['dup', 'dup']
        result = mtools.construct_new_unique(data, 'unique_code')
        self.assertEqual(result['unique_code'].tolist(), ['Kano_Dala_W1_A', 'Kano_Gwale_W2_B'])
        self.assertEqual(result.columns.tolist().count('unique_code'), 1)
        self.assertEqual(result.columns[0], 'unique_code')

    def test_without_one_it_is_added_first_as_before(self):
        result = mtools.construct_new_unique(mlos(), 'unique_code')
        self.assertEqual(result.columns[0], 'unique_code')
        self.assertEqual(result.shape[1], 5)


def crash_in_a_library():
    def our_inner():
        _text(None)

    def our_middle():
        our_inner()

    try:
        our_middle()
    except TypeError as error:
        return error


class FailedJobDetail(unittest.TestCase):
    def deep(self, depth):
        if depth:
            return self.deep(depth - 1)
        raise ValueError('boom')

    def test_the_innermost_three_frames_are_still_there(self):
        detail = classify.describe_exception(crash_in_a_library())
        self.assertEqual([line.split(' in ')[1] for line in detail.splitlines()[1:]], ['our_middle', 'our_inner', '_text'])

    def test_the_hash_does_not_change_with_the_extra_frames(self):
        error = crash_in_a_library()
        before = classify.traceback_hash(error)
        classify.describe_exception(error)
        self.assertEqual(classify.traceback_hash(error), before)
        self.assertEqual(len(before), 40)

    def test_toolbox_frames_above_the_crash_are_kept(self):
        class Frame(types.SimpleNamespace):
            pass

        def frame(path, name, line):
            return Frame(filename=path, name=name, lineno=line)

        stack = [frame('/app/src/toolbox/apps/mlos/qc_mlos.py', 'validate_mlos', 67),
                 frame('/app/src/toolbox/mlos/mtools.py', 'get_admin_col', 73),
                 frame('/app/.venv/lib/site-packages/fuzzywuzzy/process.py', 'extractBests', 120),
                 frame('/app/.venv/lib/site-packages/fuzzywuzzy/process.py', 'extractWithoutOrder', 78),
                 frame('/app/.venv/lib/site-packages/fuzzywuzzy/utils.py', 'full_process', 95),
                 frame('/app/.venv/lib/site-packages/fuzzywuzzy/string_processing.py', 'replace', 26)]
        from unittest import mock
        with mock.patch.object(classify.traceback, 'extract_tb', return_value=stack):
            detail = classify.describe_exception(TypeError('x'))
        lines = detail.splitlines()
        self.assertEqual(lines[0], 'TypeError: x')
        self.assertEqual([line.split(' in ')[1] for line in lines[1:]],
                         ['validate_mlos', 'get_admin_col', 'extractWithoutOrder', 'full_process', 'replace'])

    def test_only_a_few_toolbox_frames_are_kept(self):
        error = None
        try:
            self.deep(30)
        except ValueError as caught:
            error = caught
        detail = classify.describe_exception(error)
        self.assertLessEqual(detail.count('  at '), 3 + classify.APP_FRAMES)

    def test_a_long_message_never_pushes_the_frames_out(self):
        error = None
        try:
            raise ValueError('y' * 5000)
        except ValueError as caught:
            error = caught
        detail = classify.describe_exception(error)
        self.assertLessEqual(len(detail), 2000)
        self.assertIn('  at test_h6_triage_fixes.py', detail)


if __name__ == '__main__':
    unittest.main()
