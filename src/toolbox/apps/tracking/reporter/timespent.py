from typing import Literal
from datetime import datetime

import pandas as pd
import geopandas as gpd
from fastapi import APIRouter, UploadFile

from toolbox.access.read_mgr import read_dataset
from toolbox.dataops import timespent as timespent_checks
from toolbox.reporting import execute_timespent_analysis
from toolbox.utils.offload import run_heavy
from toolbox.utils.tempfiles import afile_response

router = APIRouter()


@router.post('/reports/timespent', tags=['Reports'])
async def timespent_analysis(
        tracks_dataset: UploadFile, output: Literal['table', 'chart'],
        track_date: datetime|str=None, interval_hr: int=1):

    """
    Carry out timespent analysis based on GTS tracks data

    Parameters
    ----------
    tracks_dataset: UploadFile<br>
        dataset containing GTS Tracks<br>

    output: Literal['table', 'chart']
        Specify the type of output result to return.<br>
            ``chart`` generates the final timespent chart.<br>
            ``table`` produces the resultant table allowing you to use any specialized software to make your own charts<br>

    track_date: str
        The Date str for which to conduct the timespent analysis. Use any ISO acceptable formats. Prefers YYYY-MM-DD

    interval_hr: int:
        Specify what intervals the chart should be based on. Default is 1 hr.

    Returns
    -------
        FileResponse: CSV or PNG file of timespent analysis
    """

    tracks_data: gpd.GeoDataFrame = await read_dataset(tracks_dataset, True)
    # A date that is not a date, no tracks on the day (today, by default), an interval of 0 hours, or tracks without a
    # 'timestamp' or team code column would each stop the analysis with a Python error. Refused as bad input (422)
    # with what to fix; the milder findings come back as a warning header (hardening: DataOps).
    today: datetime = timespent_checks.parse_date(track_date) or pd.Timestamp.today()
    checks = await run_heavy(timespent_checks.validate_input, tracks_data, today, interval_hr)
    teams = await run_heavy(timespent_checks.count_teams, tracks_data, today)

    result = await run_heavy(execute_timespent_analysis, tracks_data, today, output, interval_hr)
    timespent_checks.check_output(checks, result, teams)

    suffix_map = {
        'table': 'csv',
        'chart': 'png'
    }

    if isinstance(result, pd.DataFrame):
        writer = result.to_csv
    else:
        writer = result.write_image

    out_media = {
        'table': 'text/csv',
        'chart': 'image/png'
    }

    suffix = suffix_map.get(output)
    return await afile_response(
        writer, f'.{suffix}', out_media.get(output), f'timespent_analysis.{suffix}', headers=checks.headers())
