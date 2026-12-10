"""Data checks for combining digitized micro plan (DMP) CSVs into one workbook (POST /aggregator/dmp/combine).

The tool reads every CSV of a zip, names each sheet after the LGA part of the file name, and writes one workbook.
What the zip can hold that stops it, or quietly loses data:

  * an upload that is not a zip stops the run with 'File is not a zip file';
  * a zip with no CSV files gives a workbook with no sheets, which Excel cannot write ("At least one sheet must be
    visible");
  * two files that give the same LGA name overwrite each other: only the last is kept;
  * a sheet name is limited to 31 characters and may not hold []:*?/\\ : a long name is cut, and two long names may
    be cut to the same text, the second then replacing the first; the forbidden characters stop the run;
  * a CSV with no content stops the run with 'No columns to parse from file';
  * "expand" needs an activity day column ('Day' in its name) in each sheet; a sheet without one cannot be expanded.

Only an upload that is not a zip, a zip without CSVs, and an empty CSV are refused. The rest are warnings.
"""
from __future__ import annotations

import re
import zipfile
from typing import Any, Iterable, Mapping, Optional

import pandas as pd

from toolbox.dataops.checks import Finding, Report

TOOL = 'dmp_combine'
SHEET_NAME_LIMIT = 31
FORBIDDEN_SHEET_CHARS = re.compile(r'[\[\]:*?/\\]')
NAMES_SHOWN = 6


def _names(items, limit: int = NAMES_SHOWN) -> str:
    items = [str(i) for i in items]
    return ', '.join(items[:limit]) + (f' and {len(items) - limit} more' if len(items) > limit else '')


def lga_name_of(file_name: str) -> str:
    """The sheet name the tool gives a CSV: the part of the file name after the last long dash."""
    return file_name.split('—')[-1].strip().removesuffix('.zip').replace('.csv', '')


def validate_archive(file: Any) -> Report:
    """Check the zip before it is read. `file` is a path or file object. Raises DataContractError when it is not a
    zip, or holds no CSV files; returns a Report holding the warnings about the names otherwise."""
    report = Report(TOOL)
    try:
        position = file.tell() if hasattr(file, 'tell') else None
        ok = zipfile.is_zipfile(file)
        if position is not None:
            file.seek(position)
    except Exception:
        ok = False
    if not ok:
        report.add(Finding('not_a_zip', 'The DMP upload is not a zip file. Upload the zipped folder of DMP CSVs.',
                           True, {}))
        return report.raise_if_fatal()

    with zipfile.ZipFile(file) as archive:
        names = [info.filename for info in archive.infolist() if info.filename.endswith('.csv')]
        empty = [info.filename for info in archive.infolist() if info.filename.endswith('.csv') and info.file_size == 0]
    if hasattr(file, 'seek'):
        file.seek(0)
    if not names:
        report.add(Finding('no_csv_files', 'The zip holds no CSV files, so there is nothing to combine.', True, {}))
    if empty:
        report.add(Finding(
            'empty_csv_files', f"{len(empty):,} CSV file(s) are empty ({_names(empty)}); an empty file cannot be read.",
            True, {'files': empty[:20]}))
    report.raise_if_fatal()

    sheets = [lga_name_of(n) for n in names]
    repeated = sorted({s for s in sheets if sheets.count(s) > 1})
    if repeated:
        report.add(Finding(
            'duplicate_sheet_names',
            f"{len(repeated):,} LGA name(s) come from more than one file ({_names(repeated)}); only the last file of "
            'each is kept.', False, {'names': repeated[:20]}))
    forbidden = sorted({s for s in sheets if FORBIDDEN_SHEET_CHARS.search(s)})
    if forbidden:
        report.add(Finding(
            'invalid_sheet_names',
            f"{_names(forbidden)} hold(s) characters Excel does not allow in a sheet name ([ ] : * ? / \\), so the "
            'workbook cannot be written. Rename the files.', True, {'names': forbidden[:20]}))
    cut = [s for s in sheets if len(s) > SHEET_NAME_LIMIT]
    if cut:
        cut_names = [s[:SHEET_NAME_LIMIT] for s in sheets]
        clashes = sorted({s for s in cut_names if cut_names.count(s) > 1 and s not in repeated})
        report.add(Finding(
            'long_sheet_names',
            f"{len(cut):,} sheet name(s) are longer than {SHEET_NAME_LIMIT} characters and are cut"
            + (f"; {len(clashes):,} would then clash ({_names(clashes)}), keeping only the last of each" if clashes
               else '') + '.', False, {'names': cut[:20], 'clashes': clashes[:20]}))
    return report.raise_if_fatal()


def find_day_column(frame: pd.DataFrame) -> Optional[str]:
    """The activity day column of a sheet ('Days', 'Day of Activity', ...), not a 'Day 1' column already expanded."""
    for column in frame.columns:
        if isinstance(column, str) and re.search(r'\bdays?\b', column, re.IGNORECASE) \
                and not re.fullmatch(r'\s*day\s*\d+\s*', column, re.IGNORECASE):
            return column
    return None


def check_datasets(report: Report, datasets: Mapping[str, pd.DataFrame], *, expand: bool = False,
                   day_columns: Optional[Mapping[str, Optional[str]]] = None, failed: Iterable[str] = ()) -> Report:
    """Warn about the sheets read. With `expand`, `day_columns` maps each sheet to its activity day column (None when
    it has none) and `failed` lists the sheets whose days could not be expanded."""
    empty = sorted(name for name, frame in datasets.items() if len(frame) == 0)
    if empty:
        report.add(Finding(
            'sheets_without_rows', f"{len(empty):,} sheet(s) have a header but no rows ({_names(empty)}).", False,
            {'sheets': empty[:20]}))
    if expand and day_columns is not None:
        absent = sorted(name for name in datasets if not day_columns.get(name))
        if absent:
            report.add(Finding(
                'no_day_column_to_expand',
                f"{len(absent):,} sheet(s) have no activity day column, so their days are not expanded "
                f"({_names(absent)}).", False, {'sheets': absent[:20]}))
    failed = sorted(failed)
    if failed:
        report.add(Finding(
            'expand_failed',
            f"The days of {len(failed):,} sheet(s) could not be expanded ({_names(failed)}): their day entries hold "
            'no day number, or are not text. They are written as they are.', False, {'sheets': failed[:20]}))
    report.log()
    return report
