"""Data checks for the DIP map book merger (POST /dip/merger).

The merger pairs each team's DIP PDF with the team's catchment map PDF and joins each LGA's pairs into one map book.
It pairs files by the part of their names they share ('Team 012 Ward ward, Dala LGA'), and silently skips a DIP that
has no map, or more than one. What can go wrong:

  * an upload that is not a zip stops the run with 'File is not a zip file';
  * a zip with no PDFs in it gives empty map books instead of an error (the DIPs zip holds the DIP PDFs the DIP
    generator made; the maps zip holds the catchment map PDFs);
  * a DIP with no map (or two maps) is skipped without a word, so the map book is missing that team's pages;
  * a map with no DIP is never used;
  * an LGA that was asked for but has no DIP PDFs gets an empty map book.

Only an upload that is not a zip, or a zip with no PDFs, is refused. The rest are warnings. The file name key is the
merger's own (page_key), imported lazily so this module can be tested without the PDF libraries.
"""
from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence

from toolbox.dataops.checks import Finding, Report

TOOL = 'dip_mapbook'
NAMES_SHOWN = 6


def _default_key(page: Path) -> str:
    from toolbox.mlos.planfeld.microplan.merger import page_key
    return page_key(page)


def _names(items, limit: int = NAMES_SHOWN) -> str:
    items = [str(i) for i in items]
    return ', '.join(items[:limit]) + (f' and {len(items) - limit} more' if len(items) > limit else '')


def validate_archive(path: str, label: str) -> Optional[Finding]:
    """A fatal finding when `path` is not a readable zip file."""
    if not zipfile.is_zipfile(path):
        return Finding(
            'not_a_zip', f'{label} is not a zip file. Upload the folder of PDFs as a .zip.', True, {'label': label})
    return None


def validate_input(
    dip_pdfs: Sequence[Path],
    map_pdfs: Sequence[Path],
    *,
    lgas: Optional[Iterable[str]] = None,
    key: Optional[Callable[[Path], str]] = None,
) -> Report:
    """Check the PDFs found in the two zips. `lgas` are the LGAs asked for (leave None when the whole state is
    wanted). Raises DataContractError when either zip holds no PDFs; returns a Report holding the warnings."""
    key = key or _default_key
    report = Report(TOOL)

    if not dip_pdfs:
        report.add(Finding('no_dip_pdfs', 'The DIP zip holds no PDF files. Upload the zip of DIP PDFs made by the '
                                          'DIP generator.', True, {}))
    if not map_pdfs:
        report.add(Finding('no_map_pdfs', 'The team guide maps zip holds no PDF files.', True, {}))
    report.raise_if_fatal()

    dips: dict[str, list[Path]] = {}
    maps: dict[str, list[Path]] = {}
    for page in dip_pdfs:
        dips.setdefault(key(page), []).append(page)
    for page in map_pdfs:
        maps.setdefault(key(page), []).append(page)

    no_map = sorted(k for k in dips if k not in maps)
    several = sorted(k for k in dips if k in maps and (len(maps[k]) != 1 or len(dips[k]) != 1))
    if no_map:
        report.add(Finding(
            'dips_without_map',
            f'{len(no_map):,} DIP(s) have no team guide map with the same team, ward and LGA ({_names(no_map)}), so '
            'they are left out of the map books.', False, {'count': len(no_map), 'examples': no_map[:20]}))
    if several:
        report.add(Finding(
            'ambiguous_pairs',
            f'{len(several):,} team(s) have more than one DIP or map with the same name ({_names(several)}), so '
            'they are left out of the map books.', False, {'count': len(several), 'examples': several[:20]}))
    no_dip = sorted(k for k in maps if k not in dips)
    if no_dip:
        report.add(Finding(
            'maps_without_dip',
            f'{len(no_dip):,} map(s) have no DIP ({_names(no_dip)}), so they are not used.', False,
            {'count': len(no_dip), 'examples': no_dip[:20]}))

    if lgas:
        wanted = [str(l).strip() for l in lgas if str(l).strip()]
        absent = [lga for lga in wanted if not any(f'{lga} LGA' in k for k in dips)]
        if absent:
            report.add(Finding(
                'lga_without_dips',
                f"No DIP PDF was found for {_names(absent)}. Check the LGA is spelled as in the PDFs' names; its "
                'map book will be empty.', False, {'lgas': absent[:20]}))
    return report.raise_if_fatal()
