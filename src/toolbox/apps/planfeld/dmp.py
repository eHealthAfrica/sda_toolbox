import io
import re
import zipfile
from typing import Literal

import pandas as pd
from tqdm import tqdm
from fastapi import APIRouter, UploadFile
from fastapi.responses import FileResponse

from toolbox.utils import timer, logger
from toolbox.mlos.planfeld import populate_daily_implementation_plan
from toolbox.dataops import dmp as dmp_checks
from toolbox.utils.offload import run_heavy
from toolbox.utils.tempfiles import afile_response

router = APIRouter()
logger(log_name='DMP Aggregator')


@timer(title='DMP Files Aggregation')
def extract_and_retrieve_datasets(dmp_files: UploadFile) -> dict[str, pd.DataFrame]:

    datasets = {}
    with zipfile.ZipFile(dmp_files.file, 'r') as zip_ref:
        for file_info in tqdm(zip_ref.infolist(), desc='Processing DMP files'):
            original_filename = file_info.filename
            if not original_filename.endswith('.csv'):
                continue

            lga_name = original_filename.split('—')[-1].strip().removesuffix('.zip').replace('.csv', '')
            data = zip_ref.read(original_filename)
            df = pd.read_csv(io.BytesIO(data))
            datasets[lga_name] = df

    return datasets


@router.post('/aggregator/dmp/combine', tags=['Microplan'])
async def combine_dmp_files(dmp_files: UploadFile, dip: Literal['expand', 'keep']='keep') -> FileResponse:
    """
    Combine multiple Digitized Micro Plan CSV files into a single Excel file with separate sheets for each input file.

    Parameters
    ----------
    dmp_files: UploadFile
        A zip file containing multiple DMP CSV files.

    dip: Literal['expand', 'keep']
        Specify expand to expand the implementation days into their respective columns or keep Days as its default state.

    Returns
    -------
        FileResponse: Downloadable Excel file containing combined DMP data.
    """

    # Not a zip, no CSVs, empty CSVs and sheet names Excel rejects would stop the run with a Python error: refused as
    # bad input (422) with what to fix. Repeated or cut sheet names (which lose data) come back as a warning header
    # (hardening: DataOps).
    checks = await run_heavy(dmp_checks.validate_archive, dmp_files.file)
    datasets = await run_heavy(extract_and_retrieve_datasets, dmp_files)

    def expand_days() -> dict[str, pd.DataFrame]:
        # populate_daily_implementation_plan needs the name of the activity day column, which this route never gave
        # it, so 'expand' always stopped with a TypeError. Each sheet's own day column is used; a sheet that cannot
        # be expanded is written as it is, and named in the warning.
        day_columns = {name: dmp_checks.find_day_column(df) for name, df in datasets.items()}
        failed = []
        if dip == 'expand':
            for name, df in datasets.items():
                if not day_columns[name]:
                    continue
                try:
                    datasets[name] = populate_daily_implementation_plan(df, day_columns[name])
                except Exception:
                    failed.append(name)
        dmp_checks.check_datasets(checks, datasets, expand=dip == 'expand', day_columns=day_columns, failed=failed)
        return datasets

    datasets = await run_heavy(expand_days)
    # Todo: Add a function that splits the outcome into settlements and special places {dict, [df, df]}
    def write_workbook(path: str) -> None:
        with pd.ExcelWriter(path, engine='openpyxl') as writer:
            for sheet_name, df in tqdm(datasets.items(), desc='Writing to Excel'):
                df.to_excel(writer, sheet_name=sheet_name[:31], index=False)

    return await afile_response(
        write_workbook, '.xlsx',
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'combined_dmp.xlsx',
        headers=checks.headers())
