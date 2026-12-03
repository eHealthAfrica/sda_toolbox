import logging

import pandas as pd
from fastapi import APIRouter, UploadFile
from fastapi.responses import FileResponse

from toolbox.tools import read_compiled_data, generate_output_name
from toolbox.tracks_manager.tr import read_tracks
from toolbox.access.read_mgr import read_dataset
from toolbox.mlos.validation.review.spatial.coordinate_reviewer import review_settlement_coordinates
from toolbox.utils.offload import run_heavy
from toolbox.utils.tempfiles import afile_response
from toolbox.dataops import coord_review as coord_checks

router = APIRouter()
logger = logging.getLogger('Coordinate Review')


@router.post("/coordinate_review", tags=["MLoS"])
async def settlements_coordinate_review(
        settlements_file: UploadFile, sources: UploadFile, tracks_data: UploadFile, use_osm: bool) -> FileResponse:
    """Triangulates and Evaluates Settlement Coordinates against Multiple Sources. Uses Similarity Check to find settlements
    To find settlements in other sources and calculates the distance between these sources as well checks whether
    these source settlements falls within GRID3 extent and is around GTS tracks

    Args:

    settlements_file: Path to the settlements file

    tracks_data: Path to the tracks data

    source: Excel File path with each sheet corresponding to the other sources

    use_osm: Set to True to include OSM data in Review

    Returns:
        Reviewed Dataset Output
    """
    settlements = await read_dataset(settlements_file)
    sources_dataset = await read_compiled_data(sources)
    tracks = await read_tracks(tracks_data)

    # Stops early, with a message that says which sheet is the problem, if the review would crash on these files
    # (a source sheet with no coordinate columns, an empty sheet...); `report` also collects warnings for the
    # X-Data-Warning header.
    report = await run_heavy(coord_checks.validate_input, settlements, sources_dataset, tracks, use_osm)
    source_names = list(sources_dataset) + (['osm'] if use_osm else [])     # the review adds the MLoS to the dict
    records_in = len(settlements)

    reviewed_data: pd.DataFrame = await review_settlement_coordinates(sources_dataset, settlements, tracks, use_osm)
    coord_checks.check_output(report, reviewed_data, records_in, source_names)

    save_name = generate_output_name(settlements_file.filename, 'csv', 'reviewed')
    return await afile_response(
        lambda path: reviewed_data.to_csv(path, index=False), '.csv', 'text/csv', save_name, headers=report.headers())
