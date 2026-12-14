"""The limits the DataOps checks warn at, in one place.

Every check that says "this share is too high" or "this is too few" reads its limit from here instead of carrying
its own number. The defaults below are the first guesses the checks were written with; to change one, add it to
the DATAOPS_THRESHOLDS section of configs/config.yaml, grouped by tool, and restart the backend:

    DATAOPS_THRESHOLDS:
      checkout:
        removed_share: 0.3        # warn when more than 30% of the checkout would be deleted
      tracks:
        min_points_for_shares: 200

Only the numbers a person may want to tune are here. Rules a tool itself imposes (Excel's 31-character sheet names,
team codes of three digits) stay in the check that applies them.

A value that is missing uses the default. A value that is the wrong kind (text, a share outside 0 to 1, a count that
is not a whole number) is ignored with a warning in the log and the default is used, so a typo in the config can
never switch a check off or stop a tool. A name that is not listed here is logged too, since it is probably a typo.

Only the standard library is used here, so any check module can import this one.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Mapping

logger = logging.getLogger(__name__)

CONFIG_KEY = 'DATAOPS_THRESHOLDS'

SHARE = 'share'    # a fraction of rows, 0 to 1
RATIO = 'ratio'    # a multiple of something (rows out / rows in), above 0
COUNT = 'count'    # a whole number of rows, pairs or sheets, 1 or more


@dataclass(frozen=True)
class Threshold:
    default: float
    kind: str
    meaning: str


THRESHOLDS: dict[str, Threshold] = {
    # ---- checkout
    'checkout.removed_share': Threshold(
        0.2, SHARE, 'Warn when more than this share of the checkout is not in the MLoS and would be deleted.'),
    'checkout.min_rows_for_shares': Threshold(
        10, COUNT, 'A checkout smaller than this is too small for the share above to mean anything.'),
    # ---- contact analysis
    'contact_analysis.low_match_share': Threshold(
        0.2, SHARE, 'Warn when a round finds fewer than this share of the baseline settlements in its states.'),
    # ---- MLoS update from validation files
    'mlos_update.low_match_share': Threshold(
        0.2, SHARE, 'Warn when fewer than this share of the MLoS codes appear in the validation files.'),
    # ---- submission reviewer
    'submission_reviewer.bad_location_share': Threshold(
        0.05, SHARE, 'Warn when more than this share of submissions have a blank or impossible location.'),
    'submission_reviewer.failed_share': Threshold(
        0.5, SHARE, 'Warn when more than this share of the reviewed submissions failed the review.'),
    # ---- time spent
    'timespent.blank_team_share': Threshold(
        0.05, SHARE, 'Warn when more than this share of the tracks have no team code.'),
    # ---- MLoS QC
    'mlos_qc.most_flagged_share': Threshold(
        0.5, SHARE, 'Warn when more than this share of the settlements came back flagged.'),
    'mlos_qc.most_set_aside_share': Threshold(
        0.5, SHARE, "Warn when more than this share were set aside as 'Validated Unknown' before the checks."),
    'mlos_qc.min_rows_for_shares': Threshold(
        20, COUNT, 'A file smaller than this is too small for the shares above to mean anything.'),
    # ---- duplicate checker
    'duplicate_checker.warn_pairs': Threshold(
        1_000_000, COUNT, 'Warn when more pairs than this are compared across all wards (a slow, heavy run).'),
    'duplicate_checker.no_distance_share': Threshold(
        0.5, SHARE, 'Warn when more than this share of the listed pairs could not be measured.'),
    'duplicate_checker.pairs_per_settlement': Threshold(
        1.0, RATIO, 'Warn when there are more listed pairs than this many per settlement.'),
    'duplicate_checker.min_rows_for_shares': Threshold(
        20, COUNT, 'A list smaller than this is too small for the shares above to mean anything.'),
    # ---- target area
    'target_area.min_result_share': Threshold(
        0.9, SHARE, 'Warn when fewer than this share of the settlements run have an area in the result.'),
    # ---- GTS tracks
    'tracks.min_points_for_shares': Threshold(
        100, COUNT, 'A tracks file with fewer points than this is too small for the shares below to mean anything.'),
    'tracks.unreadable_share': Threshold(
        0.05, SHARE, 'Warn when more than this share of points have coordinates or speed that cannot be read.'),
    'tracks.removed_share': Threshold(
        0.5, SHARE, 'Warn when more than this share of the readable points are removed as invalid.'),
    'tracks.few_in_states_share': Threshold(
        0.05, SHARE, 'Warn when fewer than this share of the tracks fall in the chosen states.'),
    'tracks.invalid_geometry_share': Threshold(
        0.05, SHARE, 'Warn when more than this share of the track geometries are invalid.'),
    # ---- disaggregate
    'disaggregate.many_sheets': Threshold(
        500, COUNT, 'Warn when the workbook would have more sheets than this (slow to write and to open).'),
    # ---- row counts of a finished table against what went in
    'row_count.min_ratio': Threshold(
        0.98, RATIO, 'Warn when a result has fewer rows than this share of the rows it was built from.'),
    'row_count.max_ratio': Threshold(
        1.02, RATIO, 'Warn when a QC result has more rows than this multiple of the rows it was built from.'),
}

_overrides: dict[str, float] | None = None


def _valid(name: str, value: Any, kind: str) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if kind == SHARE:
        return 0 <= value <= 1
    if kind == RATIO:
        return value > 0
    return float(value).is_integer() and value >= 1


def _flatten(section: Mapping[str, Any]) -> dict[str, Any]:
    flat: dict[str, Any] = {}
    for tool, entries in section.items():
        if isinstance(entries, Mapping):
            for key, value in entries.items():
                flat[f'{tool}.{key}'] = value
        else:
            flat[str(tool)] = entries  # also accept 'checkout.removed_share: 0.3'
    return flat


def _read_config() -> Mapping[str, Any]:
    try:
        from toolbox.configs import CONFIG
        section = CONFIG.get(CONFIG_KEY) if hasattr(CONFIG, 'get') else None
    except Exception:  # no config here (a test, a script): the defaults stand
        return {}
    if section is None:
        return {}
    if not isinstance(section, Mapping):
        logger.warning('%s in the config must list thresholds by tool; it was ignored.', CONFIG_KEY)
        return {}
    return section


def load(section: Mapping[str, Any] | None = None) -> dict[str, float]:
    """Read the overrides (from `section`, or the config) and remember the valid ones. Returns them."""
    global _overrides
    found: dict[str, float] = {}
    for name, value in _flatten(_read_config() if section is None else section).items():
        threshold = THRESHOLDS.get(name)
        if threshold is None:
            logger.warning('DataOps threshold %r is not a known threshold; it was ignored.', name)
        elif not _valid(name, value, threshold.kind):
            logger.warning('DataOps threshold %s=%r is not a valid %s; the default %s is used.',
                           name, value, threshold.kind, threshold.default)
        else:
            found[name] = int(value) if threshold.kind == COUNT else float(value)
    _overrides = found
    return dict(found)


def get(name: str) -> float:
    """The limit called `name` ('checkout.removed_share'): the configured value, or the default."""
    if name not in THRESHOLDS:
        raise KeyError(f'{name!r} is not a DataOps threshold')
    if _overrides is None:
        load()
    return _overrides.get(name, THRESHOLDS[name].default)  # type: ignore[union-attr]


def describe() -> list[dict[str, Any]]:
    """Every threshold with its default, current value and meaning, for a settings page or a log line."""
    return [{'name': name, 'kind': t.kind, 'default': t.default, 'value': get(name), 'meaning': t.meaning}
            for name, t in THRESHOLDS.items()]
