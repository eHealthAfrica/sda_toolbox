import logging


import pandas as pd
from fastapi import APIRouter, UploadFile, File
from fastapi.responses import FileResponse

from toolbox.campaign.contact_analysis import execute_contact_analysis
from toolbox.tools import read_compiled_data, generate_output_name
from toolbox.access.read_mgr import read_dataset
from toolbox.dataops import contact_analysis as contact_checks
from toolbox.utils import logger
from toolbox.utils.offload import run_heavy
from toolbox.utils.tempfiles import afile_response

router = APIRouter()
logger(log_name='Contact Analysis')

@router.post("/contact_analysis", tags=["Campaign"])
async def inter_campaign_contact_analysis(base_file: UploadFile = File(...), previous_campaign_file: UploadFile = File(...)) -> FileResponse:
    """
    Conducts contact analysis on a baseline settlement list against previous campaigns with visitation and coverage
    Parameters
    ----------
    base_file:
        Baseline Settlement List which will be used for contact analysis. Most contain a

    previous_campaign_file:
        An Excel file where each sheet corresponds to a previous campaign settlement visitation and coverage

    Raises
    -------
        a 422 data_contract error, naming the sheet, if the baseline or any previous campaign sheet is empty or has no
        state, LGA, ward or settlement name column (or one that holds numbers instead of names)


    Returns
        FileResponse CSV of computed contact analysis
    """

    base_data = await read_dataset(base_file)
    previous_campaigns: dict[str, pd.DataFrame] = await read_compiled_data(previous_campaign_file)

    # Stops early, naming the sheet, if the analysis would crash on these files (a missing state/LGA/ward/settlement
    # column, an empty sheet...); `report` also collects warnings for the X-Data-Warning header (hardening: DataOps).
    def prepare():
        report = contact_checks.validate_input(base_data, previous_campaigns)
        return report, contact_checks.round_states(base_data, previous_campaigns)

    report, (state_column, covered_states) = await run_heavy(prepare)
    records_in, round_names = len(base_data), list(previous_campaigns)

    logging.info('Starting contact analysis')
    updated_base_data: pd.DataFrame = await execute_contact_analysis(base_data, previous_campaigns)
    contact_checks.check_output(report, updated_base_data, records_in, round_names, state_column, covered_states)

    save_name = generate_output_name(base_file.filename, 'csv', 'Contact Analysis')
    return await afile_response(
        lambda path: updated_base_data.to_csv(path, index=False), '.csv', 'text/csv', save_name, headers=report.headers())
