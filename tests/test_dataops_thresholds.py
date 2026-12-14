"""Tests for the DataOps thresholds (toolbox/dataops/thresholds.py).

Run from the repo root:  python -m unittest tests.test_dataops_thresholds -v
"""
import importlib
import unittest

from tests import test_dataops  # noqa: F401
from toolbox.dataops import thresholds as th


class Fresh(unittest.TestCase):
    def tearDown(self):
        th.load({})


class Defaults(Fresh):
    def test_every_default_is_valid_for_its_kind(self):
        for name, threshold in th.THRESHOLDS.items():
            self.assertTrue(th._valid(name, threshold.default, threshold.kind), name)

    def test_names_are_tool_dot_key_and_each_has_a_meaning(self):
        for name, threshold in th.THRESHOLDS.items():
            self.assertEqual(name.count('.'), 1, name)
            self.assertTrue(threshold.meaning.endswith('.'), name)

    def test_get_returns_the_default_when_nothing_is_configured(self):
        th.load({})
        self.assertEqual(th.get('checkout.removed_share'), 0.2)
        self.assertEqual(th.get('tracks.min_points_for_shares'), 100)

    def test_an_unknown_name_is_an_error_for_the_caller(self):
        with self.assertRaises(KeyError):
            th.get('checkout.nope')


class Overrides(Fresh):
    def test_nested_and_dotted_forms_both_work(self):
        th.load({'checkout': {'removed_share': 0.3}, 'tracks.min_points_for_shares': 250})
        self.assertEqual(th.get('checkout.removed_share'), 0.3)
        self.assertEqual(th.get('tracks.min_points_for_shares'), 250)
        self.assertEqual(th.get('checkout.min_rows_for_shares'), 10)  # untouched

    def test_counts_become_whole_numbers_and_shares_floats(self):
        th.load({'disaggregate': {'many_sheets': 800.0}, 'checkout': {'removed_share': 1}})
        self.assertIsInstance(th.get('disaggregate.many_sheets'), int)
        self.assertIsInstance(th.get('checkout.removed_share'), float)

    def test_bad_values_fall_back_to_the_default_and_are_logged(self):
        bad = {'checkout': {'removed_share': 1.5}, 'tracks': {'min_points_for_shares': 2.5,
                                                            'unreadable_share': 'high', 'removed_share': True},
               'row_count': {'max_ratio': 0}}
        with self.assertLogs(th.logger, 'WARNING') as logs:
            found = th.load(bad)
        self.assertEqual(found, {})
        self.assertEqual(len(logs.records), 5)
        self.assertEqual(th.get('checkout.removed_share'), 0.2)
        self.assertEqual(th.get('row_count.max_ratio'), 1.02)

    def test_a_good_value_next_to_a_bad_one_still_applies(self):
        with self.assertLogs(th.logger, 'WARNING'):
            th.load({'checkout': {'removed_share': 0.4, 'min_rows_for_shares': 0}})
        self.assertEqual(th.get('checkout.removed_share'), 0.4)
        self.assertEqual(th.get('checkout.min_rows_for_shares'), 10)

    def test_an_unknown_name_is_logged_and_ignored(self):
        with self.assertLogs(th.logger, 'WARNING') as logs:
            th.load({'checkout': {'removd_share': 0.4}})
        self.assertIn('removd_share', logs.output[0])

    def test_a_config_section_of_the_wrong_shape_is_ignored(self):
        original = th._read_config
        try:
            th._read_config = lambda: {}
            self.assertEqual(th.load(), {})
        finally:
            th._read_config = original

    def test_describe_lists_every_threshold_with_its_current_value(self):
        th.load({'checkout': {'removed_share': 0.4}})
        rows = {row['name']: row for row in th.describe()}
        self.assertEqual(len(rows), len(th.THRESHOLDS))
        self.assertEqual((rows['checkout.removed_share']['default'], rows['checkout.removed_share']['value']), (0.2, 0.4))


# Each constant a check module carries is read from here; with nothing configured it is the value the check always had.
USED_BY = [
    ('checkout', 'REMOVED_SHARE', 'checkout.removed_share', 0.2),
    ('checkout', 'MIN_ROWS_FOR_SHARES', 'checkout.min_rows_for_shares', 10),
    ('contact_analysis', 'LOW_MATCH_SHARE', 'contact_analysis.low_match_share', 0.2),
    ('mlos_update', 'LOW_MATCH_SHARE', 'mlos_update.low_match_share', 0.2),
    ('submission_reviewer', 'BAD_LOCATION_SHARE', 'submission_reviewer.bad_location_share', 0.05),
    ('submission_reviewer', 'FAILED_SHARE', 'submission_reviewer.failed_share', 0.5),
    ('timespent', 'BLANK_TEAM_SHARE', 'timespent.blank_team_share', 0.05),
    ('mlos', 'MOST_FLAGGED_ABOVE', 'mlos_qc.most_flagged_share', 0.5),
    ('mlos', 'MOST_SET_ASIDE_ABOVE', 'mlos_qc.most_set_aside_share', 0.5),
    ('mlos', 'MIN_ROWS_FOR_SHARES', 'mlos_qc.min_rows_for_shares', 20),
    ('mlos', 'MAX_ROW_RATIO', 'row_count.max_ratio', 1.02),
    ('coord_review', 'MAX_ROW_RATIO', 'row_count.max_ratio', 1.02),
    ('duplicate_checker', 'WARN_PAIRS', 'duplicate_checker.warn_pairs', 1_000_000),
    ('duplicate_checker', 'NO_DISTANCE_ABOVE', 'duplicate_checker.no_distance_share', 0.5),
    ('duplicate_checker', 'PAIRS_PER_SETTLEMENT_ABOVE', 'duplicate_checker.pairs_per_settlement', 1.0),
    ('duplicate_checker', 'MIN_ROWS_FOR_SHARES', 'duplicate_checker.min_rows_for_shares', 20),
    ('target_area', 'MIN_RESULT_SHARE', 'target_area.min_result_share', 0.9),
    ('tracks', 'MIN_POINTS_FOR_SHARES', 'tracks.min_points_for_shares', 100),
    ('tracks', 'UNREADABLE_ABOVE', 'tracks.unreadable_share', 0.05),
    ('tracks', 'REMOVED_ABOVE', 'tracks.removed_share', 0.5),
    ('tracks', 'FEW_IN_STATES_BELOW', 'tracks.few_in_states_share', 0.05),
    ('tracks', 'INVALID_GEOMETRY_ABOVE', 'tracks.invalid_geometry_share', 0.05),
    ('disaggregate', 'MANY_SHEETS', 'disaggregate.many_sheets', 500),
]


def load_module(name):
    return importlib.import_module(f'toolbox.dataops.{name}')


class TheChecksUseThem(Fresh):
    def tearDown(self):
        super().tearDown()
        for name in {module for module, *_ in USED_BY}:
            importlib.reload(load_module(name))

    def test_nothing_configured_keeps_every_checks_old_limit(self):
        th.load({})
        for module, constant, name, old in USED_BY:
            importlib.reload(load_module(module))
            self.assertEqual(getattr(load_module(module), constant), old, f'{module}.{constant}')
            self.assertEqual(th.get(name), old, name)

    def test_a_configured_limit_reaches_the_check(self):
        th.load({'checkout': {'removed_share': 0.45}, 'tracks': {'min_points_for_shares': 7}})
        self.assertEqual(importlib.reload(load_module('checkout')).REMOVED_SHARE, 0.45)
        self.assertEqual(importlib.reload(load_module('tracks')).MIN_POINTS_FOR_SHARES, 7)

    def test_every_threshold_is_used_by_some_check(self):
        used = {name for _, _, name, _ in USED_BY} | {'row_count.min_ratio'}
        self.assertEqual(used, set(th.THRESHOLDS))


if __name__ == '__main__':
    unittest.main()
