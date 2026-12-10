"""Data checks for the checkout update (POST /campaign/checkout).

The checkout update takes the MLoS as the truth: records in the MLoS that the checkout has are updated, records it
has not are added, and records the checkout has that the MLoS does not are DELETED from the checkout. What the files
can contain that stops it, or quietly does damage:

  * the MLoS must have the columns state_name, lga_name and ward_name (the ward codes are looked up from them) and
    an eha_guid column with no blanks (a record with no eha_guid cannot be matched or added). Without them the run
    stops with a bare KeyError, or with 'Missing Column' only after the ward boundaries have been read;
  * the checkout's settlement table must have an eha_guid column;
  * a repeated eha_guid in the MLoS multiplies the checkout records it matches, and only the last of the repeats is
    kept when it is added;
  * when the MLoS shares few eha_guids with the checkout (it is the wrong state, an older or partial list, or the
    ids were regenerated), most of the checkout is deleted and replaced. That is allowed (the uploaded checkout is
    copied, never changed) but is worth saying before the copy is used;
  * a settlement whose state, LGA and ward names are not spelled as the ward boundaries spell them gets no ward code;
  * the checkout should end up with one settlement per eha_guid of the MLoS.

Only what would stop the run is refused; every other finding is a warning. REMOVED_SHARE is a first guess, set in
config.yaml (see dataops/thresholds.py). This module reads only the tables it is given; it needs no spatial libraries.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

import pandas as pd

from toolbox.dataops import thresholds
from toolbox.dataops.checks import Finding, Report, require_non_empty

TOOL = 'checkout'
GUID = 'eha_guid'
ADMIN_COLUMNS = ('state_name', 'lga_name', 'ward_name')
# Share of the checkout that would be deleted above which it is worth saying.
REMOVED_SHARE = thresholds.get('checkout.removed_share')
# A checkout smaller than this is too small for a share to mean anything.
MIN_ROWS_FOR_SHARES = thresholds.get('checkout.min_rows_for_shares')
NAMES_SHOWN = 6


def validate_mlos(settlements: pd.DataFrame) -> Report:
    """Check the MLoS before anything is read from the checkout. Raises DataContractError for what would stop the
    update; returns a Report holding the warnings otherwise."""
    report = Report(TOOL)

    empty = require_non_empty(settlements, 'The MLoS file', code='empty_mlos',
                              message='The MLoS file has no rows. Updating the checkout from it would delete every '
                                      'settlement in the checkout.')
    report.add(empty)
    if empty is not None:
        return report.raise_if_fatal()

    missing = [c for c in ADMIN_COLUMNS if c not in settlements.columns]
    if missing:
        report.add(Finding(
            'missing_admin_columns',
            f"The MLoS file has no {', '.join(repr(c) for c in missing)} "
            f"column{'s' if len(missing) > 1 else ''}. The checkout update looks up ward codes from state_name, "
            'lga_name and ward_name.', True,
            {'missing': missing, 'columns_found': [str(c) for c in list(settlements.columns)[:40]]}))
    if GUID not in settlements.columns:
        report.add(Finding(
            'no_guid_column',
            f"The MLoS file has no '{GUID}' column, so its records cannot be matched with the checkout. Run the "
            'MLoS fixer with "set global id" first.', True, {}))
    else:
        blank = int(settlements[GUID].isna().sum()) + int(
            settlements[GUID].dropna().astype(str).str.strip().eq('').sum())
        if blank:
            report.add(Finding(
                'blank_guids',
                f"{blank:,} MLoS record(s) have no '{GUID}'. A record with no id cannot be matched or added to the "
                'checkout. Run the MLoS fixer with "set global id" first.', True, {'rows': blank}))
        else:
            repeated = int(settlements[GUID].duplicated().sum())
            if repeated:
                report.add(Finding(
                    'duplicate_guids',
                    f"{repeated:,} MLoS record(s) repeat the '{GUID}' of another record. Each repeat multiplies the "
                    'checkout record it matches, and only the last of the repeats is kept when it is added.',
                    False, {'rows': repeated}))
    return report.raise_if_fatal()


def compare_with_checkout(report: Report, settlements: pd.DataFrame, checkout_settlements: pd.DataFrame) -> Report:
    """Add findings from comparing the MLoS with the checkout's settlement table (read from the uploaded database).
    Raises DataContractError when the checkout's table has no eha_guid column."""
    if GUID not in checkout_settlements.columns:
        report.add(Finding(
            'no_guid_in_checkout',
            f"The checkout's settlement table has no '{GUID}' column, so the MLoS records cannot be matched with it.",
            True, {'columns_found': [str(c) for c in list(checkout_settlements.columns)[:40]]}))
        return report.raise_if_fatal()

    in_checkout = pd.Series(checkout_settlements[GUID].dropna().unique())
    in_mlos = set(settlements[GUID].dropna().astype(str)) if GUID in settlements.columns else set()
    total = len(in_checkout)
    if total == 0:
        return report
    shared = int(in_checkout.astype(str).isin(in_mlos).sum())
    removed = total - shared
    if shared == 0:
        report.add(Finding(
            'no_shared_guids',
            f"None of the checkout's {total:,} settlements has an '{GUID}' that is in the MLoS, so every one would "
            f"be deleted and the {len(in_mlos):,} MLoS records added instead. Check the MLoS is for the same state "
            'as the checkout and has not had its global ids regenerated.', False,
            {'checkout': total, 'mlos': len(in_mlos)}))
    elif total >= MIN_ROWS_FOR_SHARES and removed / total > REMOVED_SHARE:
        report.add(Finding(
            'many_removed',
            f"{removed:,} of the checkout's {total:,} settlements ({removed / total * 100:.0f}%) are not in the MLoS "
            'and would be deleted from the checkout. If that is more than expected, the MLoS may be an older or '
            'partial list.', False, {'removed': removed, 'checkout': total, 'share': round(removed / total, 4)}))
    return report


def check_output(report: Report, summary: Mapping[str, Any], updated: pd.DataFrame, mlos_guids: int) -> Report:
    """Add warnings about the finished update. `summary` is the numbers the Checkout page shows, `updated` the updated
    settlement table, `mlos_guids` the number of distinct eha_guids in the MLoS."""
    after = summary.get('settlements_after')
    if after is not None and mlos_guids and int(after) != int(mlos_guids):
        report.add(Finding(
            'checkout_count_differs',
            f"The updated checkout holds {int(after):,} settlements but the MLoS has {int(mlos_guids):,} distinct "
            f"'{GUID}' values. They should match.", False, {'after': int(after), 'mlos': int(mlos_guids)}))

    if 'ward_code' in updated.columns:
        no_code = updated['ward_code'].isna()
        if no_code.any():
            shown = []
            if 'ward_name' in updated.columns:
                shown = sorted({str(w) for w in updated.loc[no_code, 'ward_name'].dropna().unique()})
            more = f" (for example {', '.join(shown[:NAMES_SHOWN])})" if shown else ''
            report.add(Finding(
                'no_ward_code',
                f"{int(no_code.sum()):,} settlement(s) have no ward code{more}: their state, LGA and ward names do "
                'not all match the ward boundaries. Check the spelling.', False,
                {'rows': int(no_code.sum()), 'wards': shown[:20]}))
    report.log()
    return report
