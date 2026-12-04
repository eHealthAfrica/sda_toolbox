from fastapi import APIRouter, Response, UploadFile
from fastapi.responses import StreamingResponse

from toolbox.access.read_mgr import read_dataset
from toolbox.tools import detect_number
from toolbox.dataops import daily_report as daily_checks
from toolbox.reporting import DailyReport, PostReport
from toolbox.tools import write_in_memory_zip
from toolbox.utils.offload import run_heavy

router = APIRouter()


@router.post('/reports/daily', tags=['Reports'], response_model=list[PostReport])
async def generate_campaign_daily_report(
        settlement_list: UploadFile, campaign_day_col: str, coverage_col: str, response: Response):
    """
    Generate Campaign Day Reports

    Parameters
    ----------
    settlement_list: UploadFile
        Settlement list file containing LGA and the current campaign day report column

    campaign_day_col: str
        The current campaign day report column. Defaults to Visitation

    coverage_col: str
        The Settlement Coverage Column


    Returns
    -------
        FileResponse: Zipped File of Charts and Graphs Image Reports
    """

    settlement_data = await read_dataset(settlement_list)

    # Look at the settlement list before any chart is drawn: a bad column name, a settlement with no state or
    # coverage values that are not categories would otherwise stop the run partway with a Python error.
    # Refused as bad input (422) with what to fix; anything milder comes back as a warning header.
    checks = await run_heavy(daily_checks.validate_input, settlement_data, campaign_day_col, coverage_col)

    def build_reports():
        daily_report = DailyReport(settlement_data, coverage_col, campaign_day_col)
        return daily_report.generate_report()

    # Drawing and encoding every chart is slow: keep it off the event loop.
    image_reports = await run_heavy(build_reports)
    daily_checks.check_output(checks, image_reports)
    response.headers.update(checks.headers())

    # campaign_day = detect_number(campaign_day_col)
    # zip_buffer = write_in_memory_zip(daily_report, image_reports, campaign_day)

    return image_reports
