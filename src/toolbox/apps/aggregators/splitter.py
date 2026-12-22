from typing import Literal

import pandas as pd
from tqdm import tqdm
from fastapi import UploadFile, APIRouter
from fastapi.responses import FileResponse

from toolbox.mlos.split import prepare
from toolbox.utils.offload import run_heavy
from toolbox.tools import generate_output_name
from toolbox.access.read_mgr import read_dataset
from toolbox.utils.tempfiles import afile_response
from toolbox.dataops import disaggregate as disaggregate_checks
from toolbox.tools.excel_tools import add_borders, add_data_validation_rules
from toolbox.tools.excel_validation import read_validation_rules, ValidationWriter

router = APIRouter()


@router.post('/compiler/disaggregate', tags=['Compiler'])
async def disaggregate_mlos(mlos_file: UploadFile, level: Literal['State', 'LGA', 'Ward']) -> FileResponse:
    """
    Disaggregate Settlements by ward.

    Parameters
    ----------
    mlos_file: UploadFile
        Master List of Settlement File.
    level: Literal['state, 'lga', 'ward']
        Administrative level to disaggregate settlements by.

    Returns
    -------
        FileResponse: Downloadable Excel file with settlements broken into their respective administrative levels.

    """
    mlos_data = await read_dataset(mlos_file)
    workbook_bytes = await _workbook_bytes(mlos_file)
    headers = list(mlos_data.columns)        # before prepare() adds its own columns
    level = level.lower()

    # Building the attributes and the groups touches the whole upload: keep it off the event loop.
    # If the input workbook has validation rules (drop-downs and the like), every new sheet gets exactly those;
    # only an input without any (a CSV, or a workbook with none) gets the preset rules from the config.
    attrs, data_level_group, cols_to_drop, title, report = await run_heavy(prepare, mlos_data, level)
    source_rules = await run_heavy(read_validation_rules, workbook_bytes, headers)

    def write_workbook(path: str) -> None:
        with pd.ExcelWriter(path, engine='openpyxl') as writer:
            validations = ValidationWriter(writer.book, source_rules)
            for level_code, level_data in tqdm(data_level_group, total=len(data_level_group), desc=f"Writing {level} data"):
                sheet_name = disaggregate_checks.sheet_name(level_code)
                level_data.drop(columns=cols_to_drop, inplace=True, errors='ignore')

                level_data.to_excel(writer, sheet_name=sheet_name, index=False)
                add_borders(writer, sheet_name, len(level_data.columns), len(level_data))
                if validations:
                    validations.apply(sheet_name, level_data)
                else:
                    add_data_validation_rules(writer, attrs.preset_attributes, sheet_name, level_data)
            validations.finish()

    output_name = generate_output_name(mlos_file.filename, 'xlsx', f"{title} Level")
    return await afile_response(
        write_workbook, '.xlsx',
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", output_name,
        headers=report.headers())


async def _workbook_bytes(upload: UploadFile) -> bytes | None:
    """The uploaded file again, if it is an .xlsx workbook (the only kind whose validation rules are read)."""
    if not str(getattr(upload, 'filename', '')).lower().endswith('.xlsx'):
        return None
    await upload.seek(0)
    return await upload.read()
