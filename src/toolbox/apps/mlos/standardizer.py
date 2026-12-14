import logging

from fastapi import APIRouter, UploadFile

from toolbox.tools import generate_output_name
from toolbox.utils import timer, logger
from toolbox.access.read_mgr import read_dataset
from toolbox.mlos.transform import standardize_mlos_records
from toolbox.dataops import mlos_standardize as standardize_checks
from toolbox.utils.offload import run_heavy
from toolbox.utils.tempfiles import afile_response

router = APIRouter()
logger(log_name='Standardize')

@timer
@router.post('/qc/standardize', tags=['MLoS'])
async def standardize_mlos(mlos_file_path: UploadFile):
    """Carry out Standardization operations to the MLoS data.<br>

    This includes:<br>
        - Removal of Whitespaces (leading, trailing and in-between words).<br>
        - Capitalize Attributes.<br>
        - Converting Abbreviations to Full words.

    Parameters
    ------------
    mlos_file_path: UploadFile
        Location of MLoS data

    Returns
    ---------
        FileResponse: Downloadable CSV file containing standardized data

    """
    logging.info('Standardization MLoS Records')
    mlos_data = await read_dataset(mlos_file_path)

    # An empty file or one with a repeated header would stop the standardizer; milder findings (no attribute
    # columns found, rows changed, repeated global ids) come back as a warning header (hardening: DataOps).
    checks = await run_heavy(standardize_checks.validate_input, mlos_data)
    rows_in = len(mlos_data)

    print('Standardizing MLOS...')
    standardized_mlos = await run_heavy(standardize_mlos_records, mlos_data)
    standardize_checks.check_output(
        checks, standardized_mlos, rows_in, guid_column=standardize_checks.find_guid_column(standardized_mlos))
    logging.info('Exporting Standardized Data')
    save_name = generate_output_name(mlos_file_path.filename, 'csv', 'standardized')
    return await afile_response(
        lambda path: standardized_mlos.to_csv(path, index=False), '.csv', 'text/csv', save_name,
        headers=checks.headers())
