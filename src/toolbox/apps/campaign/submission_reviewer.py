from fastapi import APIRouter, UploadFile, File, Form

from toolbox.campaign.submission_reviewer import review_submission
from toolbox.access.read_mgr import read_dataset
from toolbox.dataops import submission_reviewer as submission_checks
from toolbox.exceptions import NoRecordsFound
from toolbox.tools import generate_output_name
from toolbox.models import State
from toolbox.utils.offload import run_heavy
from toolbox.utils.tempfiles import afile_response

router = APIRouter()


@router.post("/submission_reviewer", tags=["Campaign"])
async def campaign_submissions_reviewer(data: UploadFile = File(...), state: State=Form(None)):
    """
    Review a campaign submission dataset to ensure that the submissions are consistent with the reported LGA and Ward

    Parameters
    ----------
    data : UploadFile
        The dataset to be reviewed

    state: State
        The current state of the campaign

    Raises
    ------
        NoRecordsFound if no records passed the review process

    Returns
    -------
        CSV File of Reviewed Dataset
    """
    dataset = await read_dataset(data)

    # A file with no state/LGA/ward/settlement or coordinate columns, names that are numbers, or none of the chosen
    # state's submissions would each stop the review with a Python error or a misleading "No Records Passed QC".
    # Refused as bad input (422) with what to fix; milder findings come back as a warning header (hardening: DataOps).
    state_name = state.value if state else None

    def prepare():
        return (submission_checks.validate_input(dataset, state_name),
                submission_checks.count_in_state(dataset, state_name))

    checks, rows_reviewed = await run_heavy(prepare)
    reviewed_dataset = await run_heavy(review_submission, dataset, state)
    submission_checks.check_output(checks, rows_reviewed, len(reviewed_dataset))

    if reviewed_dataset.empty:
        raise NoRecordsFound("Empty Dataset", "No Records Passed QC")

    save_name = generate_output_name(data.filename, 'csv', 'reviewed')
    return await afile_response(
        lambda path: reviewed_dataset.to_csv(path, index=False), '.csv', 'text/csv', save_name, headers=checks.headers())
