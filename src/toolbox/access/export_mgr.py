import io
import threading
import warnings
from zipfile import ZipFile
from typing import Literal

import pandas as pd
import geopandas as gpd


_WARNINGS_LOCK = threading.Lock()


class Exporter:
    data: pd.DataFrame | gpd.GeoDataFrame
    export_name: str

    def create_export(self):
        ...


def export_file(exporter: Exporter):
    return exporter.create_export()

import tempfile
import os


def create_spatial_sqlite(gdf: gpd.GeoDataFrame, table_name, engine: str) -> bytes:
    """Create an in-memory SQLite database with spatial data"""
    # Create a temporary file path

    assert engine in ['GPKG', 'sqlite']

    with tempfile.NamedTemporaryFile(suffix=f'.{engine.lower()}', delete=False) as tmp_file:
        temp_path = tmp_file.name

    try:
        # Save GeoDataFrame to SQLite with geopandas
        gdf.to_file(temp_path, driver=engine, layer=table_name, encoding='utf-8')

        # Read the file back into memory
        with open(temp_path, 'rb') as f:
            return f.read()
    finally:
        # Ensure the temp file is deleted even if errors occur
        try:
            os.unlink(temp_path)
        except:
            pass


def add_to_archive(
        zipper: ZipFile, data: pd.DataFrame | gpd.GeoDataFrame, file_name: str,
        db_name: str=None, db_engine: Literal['GPKG', 'sqlite']='GPKG'):

    if isinstance(data, gpd.GeoDataFrame):
        # A warning while the file is written stops the export, as before, but only for this write: a bare
        # filterwarnings('error') here stayed switched on for the whole process, so after the first Target Area or
        # H2H run every library warning (a pandas one on a database read, a deprecation) became an HTTP 500 until
        # the backend restarted. The lock is because catch_warnings restores the filters it saw on entry, which
        # two overlapping exports in different threads could otherwise leave switched on.
        with _WARNINGS_LOCK, warnings.catch_warnings():
            warnings.simplefilter('error')
            data_bytes = create_spatial_sqlite(data, file_name, db_engine)
        zipper.writestr(db_name, data_bytes)
    else:
        data_buffer = io.StringIO()
        data.to_csv(data_buffer, index=False, encoding='utf-8')
        zipper.writestr(file_name, data_buffer.getvalue())