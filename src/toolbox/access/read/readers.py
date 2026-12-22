import io
import re
import logging
import warnings
from typing import Any, Iterable, Literal
from pathlib import Path

import pandas as pd
import geopandas as gpd
from fastapi import UploadFile
from starlette.concurrency import run_in_threadpool
from functools import cached_property
from sqlalchemy import create_engine, text
from pandas.errors import ParserError, ParserWarning, DtypeWarning

from toolbox import input_notes
from toolbox.csv_encoding import read_csv
from toolbox.utils import Credential
from toolbox.spatial_mgr import GeomColumns
from toolbox.spatial_mgr import convert_to_geodata
from toolbox.tools import parse_read_parameters_ii, parse_read_parameters, build_spatial_query
from toolbox.access.read.spatial_handler import ESRIHandler, OSGeoHandler
from toolbox.exceptions import FileNotFound, NotSupportedError, NoRecordsFound

warnings.filterwarnings(action='ignore')

# How ReadDBData.read_by_geometry compares a row's geometry ({column}) with one of the query's points (p.geom).
# ST_Intersects and ST_Within take two geometries; only ST_DWithin takes a distance.
POINT_RELATIONSHIPS = {
    'dwithin': 'ST_DWithin({column}, p.geom, {{distance}})',
    'intersects': 'ST_Intersects({column}, p.geom)',
    'within': 'ST_Within(p.geom, {column})',
}
DWITHIN_DEGREES = 0.0018000180001800019   # about 200 m, for a table in EPSG:4326

class SpatialHandler:
    def __init__(self, file_path: UploadFile | str):
        self.file_path = file_path


    async def read_spatial_data(self):
        ...

    @property
    def extension(self):
        if hasattr(self.file_path, 'filename') and hasattr(self.file_path, 'file'):
            extension = self.file_path.filename.split('.')[-1]

        else:
            extension = self.file_path.split('.')[-1]

        return extension


class Reader:
    def __init__(self, directory: str):
        self.directory = Path(directory)
    
    def read_data(self, **kwargs):
        ...


class ReadGeoData:
    """Reads Spatial Datasets"""
    def __init__(self, file_path: UploadFile, table_name: str=None):
        self.file_path = file_path
        self.table_name = table_name

    async def read_data(self) -> gpd.GeoDataFrame:
        handler = SpatialHandler(self.file_path)
        layer_extension =  handler.extension


        if layer_extension not in ['shp', 'kml', 'kmz', 'sqlite', 'gpkg', 'zip']:
            raise NotSupportedError('Not Compatible', f'{layer_extension} is not supported with ReadGeoData')

        if layer_extension in ['shp', 'zip']:
            data = await ESRIHandler(self.file_path).read_spatial_data()
            return data

        if layer_extension in ['sqlite', 'gpkg', 'db']:
            return await OSGeoHandler(self.file_path, self.table_name).read_spatial_data()

        # if layer_extension == 'kmz':
        #     return self._read_kmz(self.file_path)

        else:
            raise FileNotFound('Not Found', 'Cannot Read File. Not Supported')

    @staticmethod
    def read_gdb(gdb: Path, layer_name: str):
        return gpd.read_file(gdb, driver='FileGDB', layer=layer_name)


class ReadTableData:
    def __init__(self, file_path: UploadFile| str, has_coord: bool):
        self.file_path = file_path
        self.has_coord = has_coord

    async def read_data(self, sheet_name: str=0) -> pd.DataFrame | gpd.GeoDataFrame:
        if hasattr(self.file_path, 'filename') and hasattr(self.file_path, 'file'):
            extension = self.file_path.filename.split(".")[-1]
        else:
            extension = self.file_path.split(".")[-1]

        if extension not in ['csv', 'xls', 'xlsx']:
            raise FileNotFound('missing file', f'{self.file_path} is not a valid file')

        if hasattr(self.file_path, 'filename'):
            logging.info(f'Reading File: {self.file_path.filename}')
            read_file = await self.file_path.read()
            content = io.BytesIO(read_file)
        else:
            logging.info(f'Reading File: {self.file_path}')
            content = self.file_path

        # Parsing is CPU-bound pandas work. In a worker thread it no longer freezes every other
        # request (health checks included) while a large file is read (hardening H7).
        return await run_in_threadpool(self._parse, content, extension, sheet_name)

    def _parse(self, content: Any, extension: str, sheet_name: str | int) -> pd.DataFrame | gpd.GeoDataFrame:
        name = input_notes.display_name(self.file_path)
        try:
            if extension == 'csv':
                logging.info('Reading CSV File')
                # Not pd.read_csv: a file saved as Windows-1252 (curly apostrophes from Excel) is read, with a warning.
                data = read_csv(content, name=name)

            else:
                logging.info('Reading Excel File')
                data = pd.read_excel(content, engine='openpyxl', sheet_name=sheet_name)
                if isinstance(data, dict):
                    for value in data.values():
                        data = value
                        break

        except (ParserError, ParserWarning, DtypeWarning) as e:
            logging.warning(f'Error: {e}. Attempting Alternate Solution...')
            if hasattr(content, 'seek'):
                content.seek(0)  # the failed attempt already consumed the upload; read it again from the start
            data = self.read_data_from_csv(content, self.has_coord, name) # noqa
            # The tolerant read drops malformed rows without a word; say so (shown as a data warning).
            input_notes.report_skipped_rows(content, len(data), name)

        if not self.has_coord:
            return data

        geo_columns: GeomColumns = GeomColumns.get_geom_cols(data, self.has_coord)
        return convert_to_geodata(data, geo_columns)

    @classmethod
    def read_data_from_csv(cls, data: Any, is_tracks: bool, name: str | None = None):
        try:
            # Use pandas' optimized CSV reader with error handling
            df = read_csv(
                data,
                name=name,
                on_bad_lines='skip', # or 'skip' depending on requirements
                header=0,
                low_memory=False
            )

            return df

        except Exception as e:
            logging.error(f"Failed to read CSV: {e}")
            raise


class ReadDBData(Reader):
    """Reads one database table through a SQLAlchemy engine.

    Every read goes through a SQLAlchemy connection. It used to hand pandas a raw psycopg2 connection,
    which makes pandas emit "pandas only supports SQLAlchemy connectable..." on every call; whenever the
    process's warning filter was set to raise, that warning became a 500 on /uuid_check, the GTS team
    review and anything else that read a plain table (found by the canary). The engine is disposed after
    each read, so no connection is left open per reader."""

    def __init__(self, db_table: str, is_spatial: bool, credential: Credential = None):
        self.credential = credential if credential else Credential()
        self.db_table = db_table
        self.is_spatial = is_spatial
        self.engine = create_engine(self.credential.connection_string)
        super().__init__(db_table)

    def read_data(self, params: dict[str, Any]=None, columns: list[str] | None = None) -> pd.DataFrame | gpd.GeoDataFrame:
        """`columns` limits the SELECT to those columns (all of them when omitted). They are names from our own code,
        never user input; each is quoted as an identifier."""
        selected = ", ".join('"' + column.replace('"', '""') + '"' for column in columns) if columns else '*'
        query = f'SELECT {selected} FROM {self.db_table}'
        values = None

        if params:
            fields_map, values = parse_read_parameters_ii(params)
            query += f" WHERE {fields_map}"

        logging.info(f'Reading Database Table: {self.db_table}')

        try:
            with self.engine.connect() as conn:
                if self.is_spatial:
                    query = text(query)
                    data: gpd.GeoDataFrame = gpd.read_postgis(sql=query, con=conn, geom_col=self.geo_col, params=values)
                    data.rename_geometry('geometry', inplace=True) if 'geom' in data.columns else None

                else:
                    # text() so the ':name' placeholders are bound here too (a plain string reached psycopg2 as-is).
                    data: pd.DataFrame = pd.read_sql(text(query), conn, params=values)

                if data.empty:
                    columns = ", ".join([col for col in params.keys()]) if params else ""
                    value_str = ", ".join(val for val in values) if params else ""
                    raise NoRecordsFound(
                        'No Records found', f'No Records in for {value_str} in {columns} in {self.db_table} was found')

                return data
        finally:
            self.engine.dispose()

    def read_by_geometry(self, relationship: Literal['dwithin', 'intersects', 'within'], geometries: list,
                         distance: float = DWITHIN_DEGREES) -> gpd.GeoDataFrame:
        """The rows whose geometry relates to any of the given points (WKT, longitude/latitude, EPSG:4326):

          dwithin     within `distance` of a point, in the table's units (degrees for a 4326 table; the default is
                      about 200 m)
          intersects  touching or covering a point
          within      the point lies within the row's geometry (a polygon containing it). The points are the
                      subject, because nothing but a point can lie within a point.
        """
        if relationship not in POINT_RELATIONSHIPS:
            raise ValueError(f"relationship must be one of {', '.join(POINT_RELATIONSHIPS)}, not {relationship!r}")
        if not geometries:
            return gpd.GeoDataFrame(geometry=[], crs=4326)
        predicate = POINT_RELATIONSHIPS[relationship].format(column=f't.{self.geo_col}')
        if relationship == 'dwithin':
            distance = float(distance)
            if not distance >= 0:          # also refuses NaN
                raise ValueError(f'distance must be a number of at least 0, not {distance!r}')
            predicate = predicate.format(distance=repr(distance))

        point_query = build_spatial_query(geometries)
        spatial_query = f"""
            {point_query}

            SELECT DISTINCT t.*
            FROM {self.db_table} t
            JOIN pts p
              ON {predicate};"""

        try:
            with self.engine.connect() as conn:
                data: gpd.GeoDataFrame = gpd.read_postgis(sql=spatial_query, con=conn, geom_col=self.geo_col)
                data.rename_geometry('geometry', inplace=True) if 'geom' in data.columns else None

                return data
        finally:
            self.engine.dispose()

    def record_exists(self, params: dict[str, Any]) -> bool:
        query = f'SELECT * FROM {self.db_table}'
        values = None

        if params:
            fields_map, values = parse_read_parameters(params)
            query += f" WHERE {fields_map}"

        try:
            with self.engine.connect() as conn:
                res: pd.DataFrame = pd.read_sql(query, conn, params=values)
        finally:
            self.engine.dispose()

        return not res.empty

    def existing_values(self, field: str, values: Iterable[str], chunk_size: int = 1000) -> set[str]:
        """Return the subset of `values` already present in `self.db_table` (case-insensitive).

        Uses one connection and chunks of `= ANY(:vals)` instead of one query and engine disposal per value."""
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', field):
            raise ValueError(f'Invalid field name: {field!r}')
        distinct = list(dict.fromkeys(str(v) for v in values))
        if not distinct:
            return set()

        stmt = text(f'SELECT DISTINCT LOWER({field}) FROM {self.db_table} WHERE LOWER({field}) = ANY(:vals)')
        found_lower: set[str] = set()
        try:
            with self.engine.connect() as conn:
                for i in range(0, len(distinct), chunk_size):
                    chunk = [v.lower() for v in distinct[i:i + chunk_size]]
                    rows = conn.execute(stmt, {'vals': chunk}).fetchall()
                    found_lower.update(str(row[0]).lower() for row in rows if row and row[0] is not None)
        finally:
            self.engine.dispose()

        return {v for v in distinct if v.lower() in found_lower}

    @cached_property
    def geo_col(self):
        with self.engine.connect() as conn:
            result = conn.execute(
                text(
                    """
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_name = :table_name
                    AND data_type = 'USER-DEFINED'
                    AND udt_name = 'geometry'
                    """
                ),
                {'table_name': self.db_table},
            ).fetchone()

        if result:
            geometry_column = result[0]
            return geometry_column

        print(f"No geometry column found in table: {self.db_table}")
        logging.warning(f"No geometry column found in table: {self.db_table}")
        return None
