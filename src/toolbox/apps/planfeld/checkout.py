import json
import os
import zipfile

from fastapi import APIRouter, UploadFile, File, Form
from fastapi.responses import FileResponse
import geopandas as gpd
import pandas as pd

from toolbox.access.read_mgr import read_dataset
from toolbox.utils.tempfiles import afile_response, remove_file
from toolbox.mlos.planfeld.checkout_mgr.sync_db import Checkout, synchronize_checkout_datasets

router = APIRouter()


def settlement_table_csv(settlements: pd.DataFrame) -> str:
    """The updated settlement table as CSV text, without its geometry (the coordinates are in the latitude and
    longitude columns; the geometry itself is in the database)."""
    frame = pd.DataFrame(settlements)
    geometry = [column for column in frame.columns if column == 'geometry' or str(frame[column].dtype) == 'geometry']
    return frame.drop(columns=geometry).to_csv(index=False, encoding='utf-8')


@router.post('/campaign/checkout', tags=['Campaign'])
async def update_checkout(
        settlement: UploadFile = File(...),
        db_checkout: UploadFile = File(...),
        new_takeoff: UploadFile= File(None)) -> FileResponse:
    """
    Update Spatial Lite MLoS and Takeoff Point checkout with MLoS.
    Parameters
    ----------
    settlement: Settlement list file
    db_checkout: Spatial Lite DB of previous Settlement records containing settlement list and takeoff point tables
    new_takeoff: New Takeoff point table with coordinates

    Returns
    -------
    Zip file with the updated Spatial Lite DB and a CSV of the updated settlement table
    """
    settlements = await read_dataset(settlement)
    new_takeoff_data = await read_dataset(new_takeoff) if new_takeoff else gpd.GeoDataFrame()
    checkout_ds = Checkout(db_checkout)
    # The uploaded checkout is copied and the copy is changed; the copy is deleted once it is in the zip.
    result = await synchronize_checkout_datasets(settlements, checkout_ds, new_takeoff_data)
    updated_checkout: str = result.path

    stem, extension = os.path.splitext(os.path.basename(db_checkout.filename or 'checkout.sqlite'))
    database_name = f'{stem or "checkout"}_updated{extension or ".sqlite"}'
    table_name = f'{stem or "checkout"}_updated_settlements.csv'

    def write_zip(path: str) -> None:
        # Zipping a large database takes a while: this runs in a worker thread, not on the event loop.
        try:
            with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
                archive.write(updated_checkout, arcname=database_name)
                archive.writestr(table_name, settlement_table_csv(result.settlements))
        finally:
            remove_file(updated_checkout)

    # What the data checks found (settlements about to be deleted, no ward codes...) rides along as X-Data-Warning.
    report = getattr(result, 'report', None)
    return await afile_response(
        write_zip, '.zip', 'application/zip', 'checkout_datasets.zip',
        # The numbers the Checkout page shows; listed in sda_toolbox.py's CORS expose_headers.
        headers={'X-Checkout-Summary': json.dumps(result.summary), **(report.headers() if report else {})},
    )
