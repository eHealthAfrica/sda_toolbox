"""The fallback for settlements whose Voronoi cell meets no GRID3 extent: an extent from the building footprints
around the point (target_area/ta_utils/aspect.py), else a buffer, each cut to the settlement's own cell."""
import unittest
from unittest import mock

import geopandas as gpd
from shapely.geometry import Point, box

from toolbox.target_area.ta_utils import aspect
from toolbox.target_area.ta_utils.ta_tools import fallback_voronoi_approach
from toolbox.tools.helper import build_spatial_query

CRS = 32631
BORDER = 700_100          # cell A is west of it, cell B east
A, B = Point(700_000, 1_330_000), Point(700_600, 1_330_000)


def settlements() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame({'gid': ['A', 'B'], 'lga_location': ['L', 'L']}, geometry=[A, B], crs=CRS)


def cells() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame({'gid': ['A', 'B']}, crs=CRS, geometry=[
        box(699_000, 1_329_000, BORDER, 1_331_000), box(BORDER, 1_329_000, 701_600, 1_331_000)])


def buildings() -> gpd.GeoDataFrame:
    """A row of 8 m houses every 20 m from x=699,980 to 700,200, across the border of the two cells, plus one far
    away; stored in degrees like obuildings_fp, with its columns (no building_area_sqm)."""
    houses = [box(x, 1_329_996, x + 8, 1_330_004) for x in range(699_980, 700_201, 20)]
    houses.append(box(705_000, 1_335_000, 705_008, 1_335_008))
    return gpd.GeoDataFrame({'building_type': 'Residential', 'weight': 1.0}, index=range(len(houses)),
                            geometry=houses, crs=CRS).to_crs(4326)


class BuildingFallback(unittest.TestCase):
    def setUp(self):
        self.result = fallback_voronoi_approach(settlements(), 'gid', cells(), buildings()).set_index('gid')

    def test_every_settlement_gets_one_extent_in_metres(self):
        self.assertEqual(sorted(self.result.index), ['A', 'B'])
        self.assertEqual(self.result.crs.to_epsg(), CRS)
        self.assertTrue((self.result['type'] == 'DEFAULT').all())

    def test_the_buildings_make_the_extent_and_stop_at_the_own_cell(self):
        extent = self.result.loc['A', 'geometry']
        self.assertTrue(extent.contains(A))
        self.assertLessEqual(extent.bounds[2], BORDER + 1e-6)          # cut at the border with B's cell
        self.assertGreater(extent.bounds[2], BORDER - 1)                # ...and it reached it
        self.assertLess(extent.area, 150 * 60)                          # houses + 15 m, not degrees-sized

    def test_a_settlement_without_buildings_gets_a_buffer_in_its_own_cell(self):
        extent = self.result.loc['B', 'geometry']
        self.assertTrue(extent.contains(B))
        self.assertGreaterEqual(extent.bounds[0], BORDER - 1e-6)
        self.assertLess(extent.area, 3.15 * 100 ** 2)

    def test_the_extents_do_not_overlap(self):
        self.assertAlmostEqual(self.result.loc['A', 'geometry'].intersection(self.result.loc['B', 'geometry']).area, 0)

    def test_without_any_buildings_every_settlement_gets_the_buffer(self):
        result = fallback_voronoi_approach(settlements(), 'gid', cells(), buildings().iloc[:0]).set_index('gid')
        self.assertEqual(sorted(result.index), ['A', 'B'])
        self.assertLessEqual(result.loc['A', 'geometry'].bounds[2], BORDER + 1e-6)


class DatabaseBuildings(unittest.TestCase):
    def test_without_loaded_buildings_the_database_is_asked_with_longitude_latitude(self):
        asked = {}

        class Reader:
            def __init__(self, table, spatial):
                asked['table'] = table

            def read_by_geometry(self, relationship, wkts):
                asked['wkts'] = wkts
                return buildings()

        with mock.patch.object(aspect, 'ReadDBData', Reader):
            extents, without = aspect.aspect_voronoi_approach(settlements(), 'gid')
        lon, lat = map(float, asked['wkts'][0].strip('POINT ()').split())
        self.assertTrue(2 < lon < 15 and 4 < lat < 14, asked['wkts'][0])
        self.assertEqual(list(extents['gid']), ['A'])
        self.assertEqual(list(without['gid']), ['B'])

    def test_the_point_query_is_valid_sql(self):
        query = build_spatial_query(['POINT (7.1 12.3)', 'POINT (-1.5e-05 9)'])
        self.assertIn('ST_MakePoint(7.1, 12.3)', query)
        self.assertIn('ST_MakePoint(-1.5e-05, 9)', query)


class ReadByGeometry(unittest.TestCase):
    """The SQL ReadDBData.read_by_geometry sends for each relationship. No database: read_postgis is replaced."""

    def setUp(self):
        from toolbox.access.read import readers

        self.readers = readers
        reader = object.__new__(readers.ReadDBData)
        reader.db_table = 'obuildings_fp'
        reader.engine = mock.MagicMock()
        reader.__dict__['geo_col'] = 'geom'          # the cached_property, without asking the database
        self.reader = reader

    def sql(self, relationship, points=('POINT (7.1 12.3)',), **kwargs):
        with mock.patch.object(self.readers.gpd, 'read_postgis',
                               return_value=gpd.GeoDataFrame(geometry=[], crs=4326)) as read:
            self.reader.read_by_geometry(relationship, list(points), **kwargs)
        return ' '.join(read.call_args.kwargs['sql'].split())

    def test_dwithin_takes_the_distance(self):
        self.assertIn('ON ST_DWithin(t.geom, p.geom, 0.0018000180001800019);', self.sql('dwithin'))
        self.assertIn('ON ST_DWithin(t.geom, p.geom, 0.0005);', self.sql('dwithin', distance=0.0005))

    def test_intersects_and_within_take_two_geometries(self):
        self.assertIn('ON ST_Intersects(t.geom, p.geom);', self.sql('intersects'))
        # The point lies within the row's geometry: nothing but a point can lie within a point.
        self.assertIn('ON ST_Within(p.geom, t.geom);', self.sql('within'))

    def test_bad_input_is_refused_before_any_sql(self):
        with mock.patch.object(self.readers.gpd, 'read_postgis') as read:
            for relationship, distance in (('touches', 0.1), ('ST_Intersects(t.geom, p.geom); DROP', 0.1),
                                           ('dwithin', -1), ('dwithin', float('nan'))):
                with self.assertRaises(ValueError, msg=relationship):
                    self.reader.read_by_geometry(relationship, ['POINT (7 12)'], distance=distance)
            read.assert_not_called()

    def test_no_points_reads_nothing(self):
        with mock.patch.object(self.readers.gpd, 'read_postgis') as read:
            self.assertTrue(self.reader.read_by_geometry('within', []).empty)
            read.assert_not_called()


if __name__ == '__main__':
    unittest.main()
