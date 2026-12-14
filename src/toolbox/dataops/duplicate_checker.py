"""Data checks for the duplicate checker (POST /duplicate-deep-search).

The search compares every pair of settlements inside a ward by name, then (when it has coordinates) measures
how far apart each similar pair is. What it can get wrong, or fail on without saying why:

  * every pair in a ward is compared, so a ward with n settlements costs n x (n - 1) comparisons and the whole
    list of pairs is held in memory: one very large ward can make the run slow or run out of memory;
  * a settlement whose unique code is blank (or not text) crashes the comparison as soon as it shares a ward
    with another settlement ("Settlement name nan is not a string");
  * a unique code that is not in the State_LGA_Ward_Settlement form cannot be split into its parts when the
    result is built, which fails after all the comparing is done;
  * a settlement with no usable location cannot have its distance measured, so its pairs are listed with no
    distance and are left for a person to review;
  * a similarity threshold outside 1-100 can never match anything (above 100) or matches everything (below 0).

What stops a run is only what would have crashed it anyway, now with a message that says what to fix: an
empty file, a bad threshold, blank or non-text unique codes among settlements that share a ward, or no usable
latitude/longitude columns. Every other finding is a warning, so it can never block someone's run. The two
numbers below (the pair count and the share of pairs with no distance) are first guesses: they should be
confirmed, and can be moved or made fatal, by the people who run the duplicate check.

The column lookups are the tool's own (GeomColumns, get_admin_col), imported lazily so this module can be
tested without the spatial libraries; tests pass `find_geom_cols` and `find_admin_cols` instead.
"""
from __future__ import annotations

from typing import Any, Callable, Optional

import pandas as pd

from toolbox.dataops import thresholds
from toolbox.dataops.checks import Finding, Report, max_duplicate_share, require_non_empty

TOOL = 'duplicate_checker'

# Pairs compared across all wards above which the run is likely to be slow or to use a lot of memory.
WARN_PAIRS = thresholds.get('duplicate_checker.warn_pairs')
# Share of the listed pairs with no distance above which "most could not be measured" is worth saying.
NO_DISTANCE_ABOVE = thresholds.get('duplicate_checker.no_distance_share')
# More listed pairs than settlements is unusual for a cleaned MLoS. A list shorter than MIN_ROWS_FOR_SHARES
# is too small for a share to mean anything.
PAIRS_PER_SETTLEMENT_ABOVE = thresholds.get('duplicate_checker.pairs_per_settlement')
MIN_ROWS_FOR_SHARES = thresholds.get('duplicate_checker.min_rows_for_shares')
# State_LGA_Ward_Settlement
CODE_PARTS = 4


def _default_geom_finder(data: pd.DataFrame) -> Any:
    from toolbox.spatial_mgr import GeomColumns
    return GeomColumns.get_geom_cols(data, True)


def _default_admin_finder(data: pd.DataFrame) -> tuple[str, str]:
    from toolbox.mlos import get_admin_col
    return get_admin_col(data, 'lga'), get_admin_col(data, 'ward')


def validate_input(
    data: pd.DataFrame,
    unique_col: str,
    *,
    threshold: Optional[int] = None,
    unique_code_built: bool = False,
    find_geom_cols: Optional[Callable[[pd.DataFrame], Any]] = None,
    find_admin_cols: Optional[Callable[[pd.DataFrame], tuple[str, str]]] = None,
) -> Report:
    """Check the settlement table the search is about to run on (with its unique code in `unique_col`;
    `unique_code_built` says the code was made from the admin names because the file had none). Raises
    DataContractError for what would crash the search; returns a Report holding the warnings otherwise."""
    find_geom_cols = find_geom_cols or _default_geom_finder
    find_admin_cols = find_admin_cols or _default_admin_finder
    report = Report(TOOL)

    empty = require_non_empty(data, 'The settlements file', code='empty_settlements',
                              message='The settlements file has no rows, so there is nothing to check.')
    report.add(empty)
    if empty is not None:
        return report.raise_if_fatal()

    report.add(_threshold(threshold))
    wards = _ward_keys(data, find_admin_cols)
    report.add(
        _unusable_codes(data, unique_col, unique_code_built, wards),
        _coordinates(data, find_geom_cols),
        _code_format(data, unique_col),
        max_duplicate_share(
            data, unique_col, 'the settlements file', warn_above=0.0, code='duplicate_unique_codes',
            message="{n:,} settlement(s) repeat a code already used in '{column}', so the search treats them as the "
                    "same settlement and their sources and distances may be mixed up."),
        _large_wards(wards),
    )
    return report.raise_if_fatal()


def _threshold(threshold: Optional[int]) -> Optional[Finding]:
    if threshold is None or 0 <= threshold <= 100:
        return None
    return Finding(
        'invalid_threshold',
        f'The similarity threshold is {threshold}, but it is a percentage match between two names, so it must be '
        'between 1 and 100 (0 uses the default). Above 100 nothing can match; below 0 everything does.',
        True, {'threshold': threshold})


def _ward_keys(data: pd.DataFrame, find_admin_cols: Callable[[pd.DataFrame], tuple[str, str]]) -> Optional[pd.Series]:
    """The ward each settlement is compared in, written the way the search groups them (LGA and ward name),
    or None when the LGA and ward columns cannot be found (the search itself will say so)."""
    try:
        lga, ward = find_admin_cols(data)
        return data[lga].astype(str) + '_' + data[ward].astype(str)
    except Exception:
        return None


def _is_text(value: Any) -> bool:
    return isinstance(value, str)


def _unusable_codes(data: pd.DataFrame, unique_col: str, built: bool, wards: Optional[pd.Series]) -> Optional[Finding]:
    if unique_col not in data.columns:
        return None
    bad = ~data[unique_col].map(_is_text)
    n = int(bad.sum())
    if n == 0:
        return None
    details = {'column': unique_col, 'unusable': n, 'total': len(data)}
    # A blank code only breaks the search when it shares a ward with another settlement: every pair in the
    # ward is compared, and the name of the blank one cannot be read.
    if wards is None:
        shares_a_ward = len(data) >= 2
    else:
        shares_a_ward = bool((wards[bad].map(wards.value_counts()) >= 2).any())
    what = ('are missing a state, LGA, ward or settlement name, so no unique code could be built for them'
            if built else f"have no unique code in '{unique_col}' (or one that is not text)")
    if shares_a_ward:
        return Finding(
            'unusable_unique_codes',
            f'{n:,} settlement(s) {what}, so the search cannot compare them with the other settlements in their '
            'ward. Fill them in and run the check again.',
            True, details)
    return Finding(
        'missing_unique_codes',
        f'{n:,} settlement(s) {what}, so they are not checked for duplicates.', False, details)


def _coordinates(data: pd.DataFrame, find_geom_cols: Callable[[pd.DataFrame], Any]) -> Optional[Finding]:
    try:
        found = find_geom_cols(data)
    except ImportError:
        return None  # the spatial libraries are not available here, so the columns cannot be judged
    except Exception:
        found = None
    latitude = getattr(found, 'latitude', None)
    longitude = getattr(found, 'longitude', None)
    if latitude not in data.columns or longitude not in data.columns:
        return Finding(
            'no_coordinate_columns',
            'No usable latitude and longitude columns were found. They must be numeric (decimal degrees); '
            'a single text value in a coordinate column stops it being read as coordinates.',
            True, {'columns_found': [str(c) for c in list(data.columns)[:40]]})

    lat = pd.to_numeric(data[latitude], errors='coerce')
    lon = pd.to_numeric(data[longitude], errors='coerce')
    blank = lat.isna() | lon.isna()
    impossible = ~blank & (~lat.between(-90, 90) | ~lon.between(-180, 180))
    origin = ~blank & lat.eq(0) & lon.eq(0)
    n, total = int((blank | impossible | origin).sum()), len(data)
    if n == 0:
        return None
    return Finding(
        'unusable_coordinates',
        f"{n:,} of {total:,} settlements ({n / total * 100:.1f}%) have a blank or impossible location (no number, "
        "outside valid latitude/longitude, or 0,0), so the distance to a similar settlement cannot be measured "
        "and their pairs are listed with no distance, for a person to review.",
        False, {'unusable': n, 'blank': int(blank.sum()), 'impossible': int(impossible.sum()),
                'origin': int(origin.sum()), 'total': total, 'latitude': latitude, 'longitude': longitude})


def _code_format(data: pd.DataFrame, unique_col: str) -> Optional[Finding]:
    if unique_col not in data.columns:
        return None
    text = data[unique_col][data[unique_col].map(_is_text)]
    if text.empty:
        return None
    short = text.str.count('_') < CODE_PARTS - 1
    n = int(short.sum())
    if n == 0:
        return None
    return Finding(
        'unexpected_code_format',
        f"{n:,} unique code(s) in '{unique_col}' are not in the State_LGA_Ward_Settlement form. The result splits "
        "each code into its parts, so if any duplicates are found the result cannot be built.",
        False, {'column': unique_col, 'count': n, 'total': len(text)})


def _large_wards(wards: Optional[pd.Series]) -> Optional[Finding]:
    if wards is None or wards.empty:
        return None
    sizes = wards.value_counts()
    pairs = int((sizes * (sizes - 1)).sum())
    if pairs <= WARN_PAIRS:
        return None
    largest = int(sizes.max())
    return Finding(
        'very_many_pairs',
        f'Comparing every pair of settlements inside each ward means {pairs:,} comparisons; the largest ward has '
        f'{largest:,} settlements. That can be slow and use a lot of memory, and if the server runs out the run '
        'fails. Check that the ward names are filled in and spelled consistently.',
        False, {'pairs': pairs, 'largest_ward': largest, 'wards': int(len(sizes))})


def check_output(report: Report, result: pd.DataFrame, rows_in: int) -> Report:
    """Add warnings about the finished pair list to `report`. `rows_in` is the number of settlements the
    search was given."""
    pairs = len(result)
    if pairs:
        if 'distance' in result.columns and pairs >= MIN_ROWS_FOR_SHARES:
            missing = int(result['distance'].isna().sum())
            if missing / pairs > NO_DISTANCE_ABOVE:
                report.add(Finding(
                    'pairs_without_distance',
                    f'{missing / pairs * 100:.0f}% of the pairs ({missing:,} of {pairs:,}) have no distance, so the '
                    'review has only the names to go on. Check the latitude and longitude columns.',
                    False, {'pairs': pairs, 'without_distance': missing}))
        if rows_in >= MIN_ROWS_FOR_SHARES and pairs > rows_in * PAIRS_PER_SETTLEMENT_ABOVE:
            report.add(Finding(
                'many_pairs',
                f'{pairs:,} potential duplicate pairs were found among {rows_in:,} settlements. That is unusually '
                'many: the threshold may be too low, or the settlement names may not be standardised.',
                False, {'pairs': pairs, 'settlements': rows_in}))
    report.log()
    return report
