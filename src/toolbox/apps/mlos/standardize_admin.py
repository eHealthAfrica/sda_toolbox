import logging

from fastapi import APIRouter, UploadFile

from toolbox.tools import generate_output_name
from toolbox.utils import logger
from toolbox.access.read_mgr import read_dataset
from toolbox.dataops import mlos_admin_standardize as admin_checks
from toolbox.mlos.admin_boundary import dataset_states, read_boundary, standardize_admin_names, states_without_boundary
from toolbox.utils.offload import run_heavy
from toolbox.utils.tempfiles import afile_response

router = APIRouter()
logger(log_name='MLoS Admin Standardize')


@router.post('/qc/standardize/admin', tags=['MLoS'])
async def standardize_admin_boundary(mlos_file: UploadFile):
    """Standardize the state, LGA and ward names of an MLoS to the ward boundary.<br>

    This includes:<br>
        - Title-casing the state, LGA, ward and settlement names.<br>
        - Matching each LGA, then each ward within its LGA, to the spelling in the ward boundary layer.

    The response carries an `X-Admin-Summary` header with the number of unique states, LGAs and wards before and
    after, and the names of the state, LGA and ward columns it used, so the page can show them and list the names
    that changed. When the output has fewer of any of them than the upload, the run still
    finishes and the file can still be downloaded: the `X-Data-Warning` header says so.

    Parameters
    ------------
    mlos_file: UploadFile
        Location of MLoS data

    Raises
    -------
        a 422 data_contract error if the file is empty, has no state, LGA, ward or settlement column (or one that
        holds numbers instead of names), or none of its states is in the ward boundary layer

    Returns
    ---------
        FileResponse: Downloadable CSV file containing the standardized data

    """
    logging.info('Standardizing MLoS admin names')
    mlos_data = await read_dataset(mlos_file)

    # The columns, what stops the run, the unique names the upload has and the states to look up in the boundary layer.
    def prepare():
        columns = admin_checks.find_admin_columns(mlos_data)
        report = admin_checks.validate_input(mlos_data, columns)
        return (report, columns, admin_checks.count_admin_names(mlos_data, columns),
                dataset_states(mlos_data, columns['state']))

    report, columns, counts_in, states = await run_heavy(prepare)
    rows_in = len(mlos_data)

    # Reading the boundary and the fuzzy matching of every LGA and ward take a while: kept off the event loop.
    def standardize():
        boundary = read_boundary(states)
        standardized = standardize_admin_names(mlos_data, columns, boundary)
        return standardized, states_without_boundary(states, boundary)

    standardized_mlos, states_not_found = await run_heavy(standardize)
    counts_out = await run_heavy(admin_checks.count_admin_names, standardized_mlos, columns)

    # Fewer unique states, LGAs or wards than the upload is a warning, never a reason to hold the file back.
    admin_checks.check_output(report, counts_in, counts_out, rows_in, len(standardized_mlos), states_not_found)

    save_name = generate_output_name(mlos_file.filename, 'csv', 'admin_standardized')
    return await afile_response(
        lambda path: standardized_mlos.to_csv(path, index=False), '.csv', 'text/csv', save_name,
        # X-Admin-Summary is listed in sda_toolbox.py's CORS expose_headers.
        headers=admin_checks.response_headers(
            report, counts_in, counts_out, len(standardized_mlos), states_not_found, columns))
