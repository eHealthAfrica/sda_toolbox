"""Regression tests for two things the canary found while calibrating its MLoS standardize check.

1. Exporting a GeoDataFrame to a zip (Target Area, H2H) used to call warnings.filterwarnings('error') for the whole
   process, so after the first such run every library warning, anywhere, became an HTTP 500 until the backend
   restarted. It is now limited to the one write.
2. update_abbreviations passed re.IGNORECASE to re.sub as its `count` argument: only the first two matches were
   replaced and Python 3.13 raised a DeprecationWarning for it (an error, given the filter above).

Both need the spatial libraries, so they are skipped where those are not installed.
"""
import os
import sys
import unittest
import warnings
import zipfile
import io
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'src'))

try:
    import geopandas as gpd
    from shapely.geometry import Point
    from toolbox.access import export_mgr
    HAVE_SPATIAL = True
except ImportError:  # pragma: no cover - depends on the environment
    HAVE_SPATIAL = False


@unittest.skipUnless(HAVE_SPATIAL, 'geopandas is not installed')
class ExportDoesNotLeakTheWarningFilter(unittest.TestCase):
    def test_a_geodataframe_export_leaves_the_process_filters_as_they_were(self):
        before = list(warnings.filters)
        gdf = gpd.GeoDataFrame({'a': [1, 2]}, geometry=[Point(0, 0), Point(1, 1)], crs='EPSG:4326')
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, 'w') as zipper:
            export_mgr.add_to_archive(zipper, gdf, 'points', 'points')
            self.assertIn('points', zipper.namelist())
        self.assertEqual(warnings.filters, before)
        with warnings.catch_warnings(record=True) as caught:
            warnings.warn('a library warning', UserWarning)  # must not raise
        self.assertEqual(len(caught), 1)

    def test_a_warning_during_the_write_still_stops_that_export_and_still_restores_the_filters(self):
        before = list(warnings.filters)

        def noisy(*args, **kwargs):
            warnings.warn('column names truncated', UserWarning)
            return b'x'

        gdf = gpd.GeoDataFrame({'a': [1]}, geometry=[Point(0, 0)], crs='EPSG:4326')
        with mock.patch.object(export_mgr, 'create_spatial_sqlite', noisy):
            with zipfile.ZipFile(io.BytesIO(), 'w') as zipper:
                with self.assertRaises(UserWarning):
                    export_mgr.add_to_archive(zipper, gdf, 'points', 'points')
        self.assertEqual(warnings.filters, before)


@unittest.skipUnless(HAVE_SPATIAL, 'the toolbox spatial libraries are not installed')
class AbbreviationsReplaceEveryMatch(unittest.TestCase):
    def test_every_occurrence_is_replaced_whatever_its_case_and_nothing_warns(self):
        from toolbox.mlos.transformers import common
        import pandas as pd
        patterns = {'RD': 'Road', 'ST': 'Street'}
        row = pd.Series({'Settlement': 'rd one RD two Rd three. rD four St'})
        with mock.patch.object(common, 'CONFIG', {'ABBREVS': {'SETTLEMENT': patterns}}):
            with warnings.catch_warnings():
                warnings.simplefilter('error')  # the DeprecationWarning used to become a crash
                text = common.update_abbreviations(row, 'Settlement')
        self.assertEqual(text, 'Road one Road two Road three. Road four Street')


if __name__ == '__main__':
    unittest.main()
