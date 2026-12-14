from fastapi import APIRouter, Response, UploadFile, Form

# from toolbox.tools import write_in_memory_zip
from toolbox.tools import find_column
from toolbox.access.read_mgr import read_dataset
from toolbox.reporting.create_reports import generate_post_implementation_report, PostReport
from toolbox.utils.offload import run_heavy
from toolbox.dataops import post_report as post_checks

router = APIRouter()


@router.post('/reports/post', tags=['Reports'], response_model=list[PostReport])
async def generate_post_implementation_reports(
        settlement_list: UploadFile, response: Response, report_col: str = Form(...)) -> list[PostReport]:
    """
    Generates all Charts and Graphs for a Campaign post implementation report

    Parameters
    ----------
    settlement_list: UploadFile
        Campaign settlements containing LGA, Ward and Column of final visitation status

    report_col: str
        The Final Visitation Status Column. Defaults to Visitation

    Returns
    -------
        list of PostReport
    """

    tracking_data = await read_dataset(settlement_list)
    report_col = find_column(tracking_data, report_col, 'raise')

    # Look at the settlement list before any chart is drawn: a missing admin column, a name with an underscore or
    # coverage values that are not categories would otherwise stop the run partway with a Python error. Refused as
    # bad input (422) with what to fix; anything milder comes back as a warning header (hardening: DataOps).
    checks = await run_heavy(post_checks.validate_input, tracking_data, report_col)
    lga_count = await run_heavy(post_checks.count_lgas, tracking_data)

    post_report: list[PostReport] = await run_heavy(generate_post_implementation_report, tracking_data, report_col)
    post_checks.check_output(checks, post_report, lga_count)
    response.headers.update(checks.headers())
    # zip_buffer = write_in_memory_zip(post_implementation_report, post_report, lga_list=lgas)

    return post_report
