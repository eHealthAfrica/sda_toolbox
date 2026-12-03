"""The buffer Target Area no longer raises "CRS mismatch" warnings (reliability goal 4: reduce failures).

`fallback_grids` clipped each settlement's grid cells with a GeoDataFrame built without a CRS, so geopandas
warned "CRS mismatch between the CRS of left geometries and the CRS of right geometries" for every settlement.
Where a warning filter turned that into an error, the whole /ta/generate_ta/buffer job failed (7 recorded failures).

Two tests:
  * behaviour - fallback_grids is loaded with a recording stand-in for geopandas; every overlay it makes must
    have the same CRS on both sides.
  * guard - the package is read as source; a GeoDataFrame built from `geometry=` alone must give its `crs=`.

Run from the repo root:  python -m unittest tests.test_ta_crs -v
"""
import ast
import unittest
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from tests.test_h7_routes import PACKAGE, load_route

CRS = 'EPSG:32631'


class FakeGdf(pd.DataFrame):
    """Just enough of a GeoDataFrame for fallback_grids: it carries a crs and nothing is reprojected."""
    _metadata = ['crs']

    @property
    def _constructor(self):
        return FakeGdf

    def __init__(self, data=None, *args, geometry=None, crs=None, **kwargs):
        if geometry is not None:
            data = {'geometry': list(geometry)}
        crs = crs if crs is not None else getattr(data, 'crs', None)  # like geopandas: wrapping keeps the CRS
        super().__init__(data, *args, **kwargs)
        self.crs = crs

    def __finalize__(self, other, method=None, **kwargs):
        result = super().__finalize__(other, method=method, **kwargs)
        if method == 'concat':  # geopandas keeps the CRS when every part has the same one
            crs = {getattr(part, 'crs', None) for part in other.objs}
            if len(crs) == 1:
                self.crs = crs.pop()
        return result

    def set_geometry(self, _name):
        return self

    @property
    def area(self):
        return pd.Series([5000.0] * len(self), index=self.index)

    def overlay(self, other, how='intersection'):
        OVERLAYS.append((self.crs, getattr(other, 'crs', None)))
        return FakeGdf({'geometry': [1] * len(self)}, crs=self.crs)


OVERLAYS: list = []


def fake_overlay(left, right, how='intersection'):
    OVERLAYS.append((left.crs, right.crs))
    return FakeGdf({'geometry': [1]}, crs=left.crs)


class FallbackGridsCrs(unittest.TestCase):
    def setUp(self):
        OVERLAYS.clear()
        self.route = load_route('target_area/ta_tools.py', geopandas=dict(GeoDataFrame=FakeGdf, overlay=fake_overlay))

    def test_every_overlay_has_the_same_crs_on_both_sides(self):
        voronoi = FakeGdf({
            'geometry': [SimpleNamespace(bounds=(0, 0, 100, 100)), SimpleNamespace(bounds=(500, 500, 650, 650))],
            'type': ['DEFAULT', 'DEFAULT'],
        }, crs=CRS)

        self.route.fallback_grids(voronoi)

        self.assertGreaterEqual(len(OVERLAYS), 3, 'one clip per settlement, then the overlay against the voronoi')
        for left, right in OVERLAYS:
            self.assertEqual(left, CRS)
            self.assertEqual(right, CRS, 'the clip polygon was built without the settlement CRS')


class FallbackGridsWithNothingToGrid(unittest.TestCase):
    def setUp(self):
        OVERLAYS.clear()

    def test_no_cells_for_any_settlement_gives_an_empty_result_not_a_crash(self):
        route = load_route('target_area/ta_tools.py', geopandas=dict(GeoDataFrame=FakeGdf, overlay=fake_overlay))
        route.create_grid_cells = lambda bounds, size, crs: FakeGdf({'geometry': []}, crs=crs)
        voronoi = FakeGdf({'geometry': [SimpleNamespace(bounds=(0, 0, 1, 1))], 'type': ['DEFAULT']}, crs=CRS)

        result = route.fallback_grids(voronoi, start_id=5)

        self.assertEqual(len(result), 0)
        self.assertTrue({'extent_type', 'area_sqm', 'rowid'} <= set(result.columns))
        self.assertEqual(result.crs, CRS)
        self.assertEqual(OVERLAYS, [], 'nothing was overlaid')

    def test_settlements_that_clip_to_nothing_are_skipped_the_same_way(self):
        def empty_overlay(left, right, how='intersection'):
            return FakeGdf({'geometry': []}, crs=left.crs)

        route = load_route('target_area/ta_tools.py', geopandas=dict(GeoDataFrame=FakeGdf, overlay=empty_overlay))
        voronoi = FakeGdf({'geometry': [SimpleNamespace(bounds=(0, 0, 100, 100))], 'type': ['DEFAULT']}, crs=CRS)
        self.assertEqual(len(route.fallback_grids(voronoi)), 0)


class NoCrsLessGeometryFrames(unittest.TestCase):
    def test_a_frame_built_from_geometry_alone_names_its_crs(self):
        offenders = []
        for path in sorted(PACKAGE.rglob('*.py')):
            tree = ast.parse(path.read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call) and getattr(node.func, 'attr', getattr(node.func, 'id', '')) == 'GeoDataFrame'):
                    continue
                keywords = {keyword.arg for keyword in node.keywords}
                if 'geometry' in keywords and not node.args and 'crs' not in keywords:
                    offenders.append(f'{path.relative_to(PACKAGE)}:{node.lineno}')
        self.assertEqual(offenders, [], 'GeoDataFrame(geometry=...) without crs= triggers "CRS mismatch" warnings')


if __name__ == '__main__':
    unittest.main()
