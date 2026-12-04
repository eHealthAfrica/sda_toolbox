"""Contact analysis: settlements with no coordinates (or no code) must not match each other across rounds.

As the string 'nan_nan' every coordinate-less settlement shared one coord_id, and pandas joins NaN keys to each other,
so each round's merge built (blank baseline rows) x (blank round rows) rows before dropping the duplicates: about
156 million rows for one national round, the MemoryError on runs with more than three rounds.
Run from the repo root:  python -m unittest tests.test_contact_analysis -v
"""
import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from toolbox.spatial_mgr import GeomColumns
from toolbox.campaign import contact_analysis as ca

GEOM = GeomColumns(latitude='latitude', longitude='longitude')
SETTLEMENT = ('Kebbi', 'Argungu', 'Gulma', 'Tudun Wada')
BLANK = ('Kebbi', 'Argungu', 'Gulma', np.nan, np.nan, np.nan)  # no settlement name (so no code), no coordinates


def dataset(round_name: str, rows: list[tuple], indicators: ca.IndicatorColumns | None) -> ca.Dataset:
    frame = pd.DataFrame(rows, columns=['state', 'lga', 'ward', 'settlement', 'latitude', 'longitude', 'visitation'])
    if indicators is None:
        frame = frame.drop(columns='visitation')
    return ca.Dataset(round=round_name, state='Kebbi', dataset=frame, geom_cols=GEOM, indicators=indicators)


class BlankKeysDoNotMatch(unittest.TestCase):
    def test_missing_coordinates_give_no_coord_id(self):
        frame = pd.DataFrame({'latitude': [12.5, np.nan, 12.5], 'longitude': [4.25, 4.25, np.nan]})
        ids = ca.create_coord_id(frame, GEOM)['coord_id']
        self.assertEqual(ids.iloc[0], '12.5_4.25')
        self.assertTrue(ids.iloc[1:].isna().all())

    def test_blank_rows_stay_one_row_each_and_are_not_found(self):
        blank = 300
        baseline = dataset('baseline', [
            (*SETTLEMENT, 12.5, 4.25, None),
            *[(*BLANK, None) for _ in range(blank)]], None)
        round_data = dataset('r1', [
            (*SETTLEMENT, 12.5, 4.25, 'Visited'),
            *[(*BLANK, 'Visited') for _ in range(blank)]],
            ca.IndicatorColumns(visitation='visitation'))

        result = ca.evaluate_contact(baseline, round_data).dataset

        self.assertEqual(len(result), blank + 1)
        self.assertEqual(result['final_r1_visitation'].iloc[0], 'Visited')
        # Before: each blank baseline row took 'Visited' from some unrelated blank row of the round.
        self.assertTrue((result['final_r1_visitation'].iloc[1:] == 'Not Found').all())

    def test_repeated_keys_in_a_round_use_the_first_row(self):
        baseline = dataset('baseline', [(*SETTLEMENT, 12.5, 4.25, None)], None)
        round_data = dataset('r1', [
            (*SETTLEMENT, 12.5, 4.25, 'Not Visited'),
            (*SETTLEMENT, 12.5, 4.25, 'Visited')],
            ca.IndicatorColumns(visitation='visitation'))

        result = ca.evaluate_contact(baseline, round_data).dataset

        self.assertEqual(len(result), 1)
        self.assertEqual(result['final_r1_visitation'].iloc[0], 'Not Visited')


if __name__ == '__main__':
    unittest.main()
