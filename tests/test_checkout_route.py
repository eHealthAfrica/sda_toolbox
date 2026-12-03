"""POST /campaign/checkout returns a zip: the updated database and a CSV of the updated settlement table.

The sync itself is covered in test_checkout_sync; here it is replaced by a stand-in that "updates" a real file,
and the real tempfiles helpers build and clean up the response, so what is checked is what the browser receives.

Run from the repo root:  python -m unittest tests.test_checkout_route -v
"""
import asyncio
import json
import os
import tempfile
import unittest
import zipfile
from types import SimpleNamespace

import pandas as pd

from tests.test_h7_routes import load_route, serving, upload, FRAME
from toolbox.utils import tempfiles

DB_BYTES = b'SQLite format 3\x00' + bytes(range(200))


async def reading(upload, *args):
    return pd.DataFrame({'eha_guid': [upload.filename]})


def route_with(settlements, summary=None, work_file=None):
    created = {}

    async def synchronize(mlos, checkout, takeoff):
        created['takeoff'] = takeoff
        path = work_file
        if path is None:
            handle, path = tempfile.mkstemp(suffix='.sqlite', dir=tempfile.gettempdir())
            os.close(handle)  # an open handle would stop the route deleting the file on Windows
        with open(path, 'wb') as written:
            written.write(DB_BYTES)
        created['path'] = path
        return SimpleNamespace(path=path, settlements=settlements, summary=summary or {'updated': 1, 'added': 2, 'removed': 3})

    route = load_route(
        'apps/planfeld/checkout.py',
        **{'toolbox.access.read_mgr': dict(read_dataset=reading),
           'geopandas': dict(GeoDataFrame=pd.DataFrame),
           'toolbox.utils.tempfiles': dict(afile_response=tempfiles.afile_response, remove_file=tempfiles.remove_file),
           'toolbox.mlos.planfeld.checkout_mgr.sync_db': dict(Checkout=lambda upload: None,
                                                              synchronize_checkout_datasets=synchronize)})
    return route, created


def call(route, name='ke_checkout.sqlite', takeoff=None):
    return asyncio.run(route.update_checkout(upload('data.csv'), upload(name), takeoff))


class TheZipTheBrowserGets(unittest.TestCase):
    def setUp(self):
        self.settlements = pd.DataFrame({
            'guid': ['a', 'b'], 'settlementname': ['Dala, East', 'Gwale'], 'latitude': [12.0, 12.1],
            'geometry': ['POINT (8 12)', 'POINT (8 12.1)']})
        self.route, self.created = route_with(self.settlements)

    def open(self, response):
        self.addCleanup(tempfiles.remove_file, response.path)
        return zipfile.ZipFile(response.path)

    def test_it_holds_the_updated_database_and_the_settlement_csv(self):
        response = call(self.route)
        with self.open(response) as archive:
            self.assertEqual(sorted(archive.namelist()), ['ke_checkout_updated.sqlite', 'ke_checkout_updated_settlements.csv'])
            self.assertEqual(archive.read('ke_checkout_updated.sqlite'), DB_BYTES)     # the file itself, not its path

    def test_the_csv_is_the_updated_table_without_its_geometry(self):
        with self.open(call(self.route)) as archive:
            table = pd.read_csv(archive.open('ke_checkout_updated_settlements.csv'))
        self.assertEqual(table.columns.tolist(), ['guid', 'settlementname', 'latitude'])
        self.assertEqual(table['settlementname'].tolist(), ['Dala, East', 'Gwale'])

    def test_the_callers_table_is_not_changed(self):
        before = self.settlements.copy()
        with self.open(call(self.route)):
            pass
        pd.testing.assert_frame_equal(self.settlements, before)

    def test_the_summary_header_and_media_type(self):
        response = call(self.route)
        self.addCleanup(tempfiles.remove_file, response.path)
        self.assertEqual(json.loads(response.headers['x-checkout-summary']), {'updated': 1, 'added': 2, 'removed': 3})
        self.assertEqual(response.media_type, 'application/zip')
        self.assertIn('checkout_datasets.zip', response.headers['content-disposition'])

    def test_the_working_copy_of_the_database_is_deleted_once_zipped(self):
        response = call(self.route)
        self.addCleanup(tempfiles.remove_file, response.path)
        self.assertFalse(os.path.exists(self.created['path']))

    def test_the_zip_is_deleted_after_the_response_is_sent(self):
        response = call(self.route)
        self.assertTrue(os.path.exists(response.path))
        asyncio.run(response.background())
        self.assertFalse(os.path.exists(response.path))

    def test_a_table_with_no_geometry_column_is_fine(self):
        route, _ = route_with(self.settlements.drop(columns='geometry'))
        with self.open(call(route)) as archive:
            self.assertIn('ke_checkout_updated_settlements.csv', archive.namelist())

    def test_a_geopackage_checkout_keeps_its_extension(self):
        with self.open(call(self.route, 'plan.gpkg')) as archive:
            self.assertIn('plan_updated.gpkg', archive.namelist())

    def test_no_takeoff_file_is_an_empty_table_not_an_error(self):
        self.addCleanup(tempfiles.remove_file, call(self.route).path)
        self.assertTrue(self.created['takeoff'].empty)

    def test_a_takeoff_file_is_read_and_passed_on(self):
        self.addCleanup(tempfiles.remove_file, call(self.route, takeoff=upload('takeoff.csv')).path)
        self.assertEqual(self.created['takeoff']['eha_guid'].tolist(), ['takeoff.csv'])

    def test_the_table_helper_drops_geometry_typed_columns_whatever_they_are_called(self):
        try:
            import geopandas as gpd
            from shapely.geometry import Point
        except ImportError:
            self.skipTest('geopandas is not installed')
        frame = gpd.GeoDataFrame({'a': [1]}, geometry=[Point(1, 2)], crs=4326).rename_geometry('geom')
        self.assertEqual(self.route.settlement_table_csv(frame).split()[0], 'a')


if __name__ == '__main__':
    unittest.main()
