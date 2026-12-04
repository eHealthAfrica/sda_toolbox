"""Read a CSV even when it was not saved as UTF-8.

Found in the live job history: the H2H tool failed eight times in a month with
`UnicodeDecodeError: 'utf-8' codec can't decode byte 0x92`. Byte 0x92 is the curly apostrophe
Excel and Windows write when a file is saved as "CSV" without the UTF-8 option, and pandas reads
UTF-8 unless told otherwise. The person got a crash for a file that was fine.

`read_csv` is `pandas.read_csv` with one difference: if the file is not valid UTF-8 it is read
again as Windows-1252 and, if that fails too, as Latin-1 (which accepts every byte). When that
happens a note is recorded (see input_notes.py) so the run carries a data warning saying the
file was not UTF-8; letters outside the Windows-1252 range would otherwise be wrong without
anyone knowing. A UTF-16 file (it starts with a byte-order mark) is read as UTF-16, with no note,
because that reading is exact.

Anything pandas raises for another reason (a malformed row, a missing file) is raised unchanged.
"""
from __future__ import annotations

import logging
import os
from typing import Any

import pandas as pd

from toolbox import input_notes

logger = logging.getLogger(__name__)

# Tried in this order after UTF-8 fails. Latin-1 maps every byte, so the last read cannot fail on encoding.
FALLBACK_ENCODINGS = ('cp1252', 'latin-1')
_UTF16_MARKS = (b'\xff\xfe', b'\xfe\xff')


def _is_path(source: Any) -> bool:
    return isinstance(source, (str, os.PathLike))


def _rewind(source: Any) -> bool:
    """Put the source back at its start so it can be read again. False when that is not possible."""
    if _is_path(source):
        return True
    try:
        source.seek(0)
        return True
    except Exception:
        return False


def _utf16_mark(source: Any) -> bool:
    """True when the file starts with a UTF-16 byte-order mark. Leaves a stream where it was."""
    try:
        if _is_path(source):
            with open(source, 'rb') as handle:
                head = handle.read(2)
        else:
            position = source.tell()
            source.seek(0)
            head = source.read(2)
            source.seek(position)
    except Exception:
        return False
    return isinstance(head, bytes) and head in _UTF16_MARKS


def read_csv(source: Any, *, name: str | None = None, **kwargs: Any) -> pd.DataFrame:
    """`pandas.read_csv(source, **kwargs)` that falls back to Windows-1252 / Latin-1 for non-UTF-8 files.

    `name` is how the file is called in the warning (the upload's file name); it defaults to the
    last part of a path. An explicit `encoding` in `kwargs` is respected and never retried."""
    if 'encoding' in kwargs:
        return pd.read_csv(source, **kwargs)

    if _utf16_mark(source):
        return pd.read_csv(source, encoding='utf-16', **kwargs)

    try:
        return pd.read_csv(source, **kwargs)
    except UnicodeDecodeError as error:
        failure = error

    for encoding in FALLBACK_ENCODINGS:
        if not _rewind(source):
            raise failure
        try:
            data = pd.read_csv(source, encoding=encoding, **kwargs)
        except UnicodeDecodeError as error:
            failure = error
            continue
        label = name or input_notes.display_name(source)
        logger.warning("CSV '%s' is not UTF-8; read as %s", label, encoding)
        input_notes.note_encoding(label, encoding)
        return data
    raise failure
