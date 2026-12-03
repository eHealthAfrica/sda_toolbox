from fastapi import APIRouter, UploadFile, File, Query
from fastapi.responses import FileResponse
import pandas as pd

from toolbox.utils import logger
from toolbox.tools import generate_output_name
from toolbox.access.read_mgr import read_dataset
from toolbox.dataops import microplan as dip_checks
from toolbox.dataops import dip_standardize as standardize_checks
from toolbox.mlos.planfeld import populate_daily_implementation_plan, standardize_dip
from toolbox.utils.offload import run_heavy
from toolbox.utils.tempfiles import afile_response

router = APIRouter()
logger(log_name='Microplan')


@router.post('/microplan', tags=['Microplan'])
async def extract_daily_plan(dip_file: UploadFile = File(...), day_col: str = Query(...)) -> FileResponse:
    """Add a Day 1, Day 2, ... column to a digitized micro plan, with Yes where the activity runs that day.

    `day_col` is the column holding the activity days (for example "Day 1, Day 3").

    The file is checked first: one without a usable day column is refused with what to fix (422), and
    smaller problems come back in the X-Data-Warning header.
    """
    dip = await read_dataset(dip_file)
    checks = await run_heavy(dip_checks.validate_input, dip, day_col)

    populated_dip = await run_heavy(populate_daily_implementation_plan, dip, day_col)
    save_name = generate_output_name(dip_file.filename, 'csv', 'DIP')
    return await afile_response(lambda path: populated_dip.to_csv(path, index=False), '.csv', 'text/csv', save_name,
                                headers=checks.headers())


@router.post('/microplan/standardize', tags=['Microplan'])
async def standardize_daily_plan(
        dip_file: UploadFile = File(...), day_col: str = Query(None), team_col: str = Query(None),
        split_teams: bool = Query(True)) -> FileResponse:
    """Standardize the activity day and team code columns of a digitized micro plan (DIP).

    The activity day becomes "Day 1, 3" (every digit written, once each, in order) and the team code a three-digit code
    ("12/13" becomes 012 and 013; a six-digit "123587" becomes 123 and 587). An "H2H" prefix is dropped ("H2H12" becomes
    012: house-to-house teams are the norm), while "SP" (Special Team) and "FP" (Fixed Post) are kept ("SP03" becomes
    SP003). With `split_teams` a settlement that lists
    several teams gets a row for each, as the validator expects; without it the codes stay in one cell, joined by ";".
    A unique_team_code column (LGA_Ward_Team) is added when the LGA and Ward columns are found.

    `day_col` and `team_col` name the columns to standardize; leave one out and the tool looks for it.

    Returns an Excel workbook with two sheets: "Standardized" holds every standardized row, and "QC Review" the rows
    that broke a rule (a team code that cannot be split, a day with no day number, a missing team or day, ...),
    as uploaded, with what to check. A row that breaks a rule never stops the run. Only a file with no usable day or
    team column is refused (422); the counts and smaller problems come back in the X-Data-Warning header.
    """
    day_col = (day_col or '').strip() or None
    team_col = (team_col or '').strip() or None
    dip = await read_dataset(dip_file)
    checks = await run_heavy(standardize_checks.validate_input, dip, day_col, team_col, split_teams)

    standardized = await run_heavy(standardize_dip, dip, day_col, team_col, split_teams)

    def write_workbook(path: str) -> None:
        with pd.ExcelWriter(path, engine='openpyxl') as writer:
            standardized.data.to_excel(writer, sheet_name='Standardized', index=False)
            standardized.review.to_excel(writer, sheet_name='QC Review', index=False)

    save_name = generate_output_name(dip_file.filename, 'xlsx', 'Standardized')
    return await afile_response(
        write_workbook, '.xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', save_name,
        headers=checks.headers())
