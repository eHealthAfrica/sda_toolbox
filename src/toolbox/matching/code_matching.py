import re

import numpy as np
import pandas as pd
from rapidfuzz import fuzz as rf_fuzz, process as rf_process

FUZZY_CODE_THRESHOLD = 92


def _normalise_name(text: str) -> str:
    text = re.sub(r'[^a-z0-9 ]', ' ', str(text).lower())
    return re.sub(r'\s+', ' ', text).strip()


def _group_codes_by_ward(codes: pd.Series) -> dict[str, list[tuple[str, str]]]:
    """{normalised State_LGA_Ward: [(original code, normalised settlement name), ...]}"""
    groups: dict[str, list[tuple[str, str]]] = {}
    for code in pd.unique(codes.dropna()):
        parts = str(code).split('_', 3)  # maxsplit keeps any '_' inside the settlement name
        if len(parts) < 4:
            continue
        ward_key = '_'.join(_normalise_name(part) for part in parts[:3])
        groups.setdefault(ward_key, []).append((code, _normalise_name(parts[3])))
    return groups


def fuzzy_match_codes(base_codes: pd.Series, comp_codes: pd.Series, threshold: int = FUZZY_CODE_THRESHOLD) -> dict[str, str]:
    """Maps each baseline unique code to the comparative code in the same ward (State_LGA_Ward, matched exactly after
    normalising) whose settlement name scores highest, if that score reaches `threshold`. Exact matches score 100."""
    base_groups, comp_groups = _group_codes_by_ward(base_codes), _group_codes_by_ward(comp_codes)
    matches: dict[str, str] = {}
    for ward, base in base_groups.items():
        comp = comp_groups.get(ward)
        if not comp:
            continue

        scores = rf_process.cdist(
            [name for _, name in base], [name for _, name in comp], scorer=rf_fuzz.token_sort_ratio, workers=-1)

        best = scores.argmax(axis=1)
        best_scores = scores[np.arange(len(base)), best]
        for (code, _), index, score in zip(base, best, best_scores):
            if score >= threshold:
                matches[code] = comp[index][0]

    return matches
