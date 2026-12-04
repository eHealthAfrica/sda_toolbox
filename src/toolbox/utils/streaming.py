"""Serving a file that is already in memory as a download.

Why this exists: ``StreamingResponse(io.BytesIO(...))`` looks harmless but is very slow for a big binary file.
Starlette iterates a file-like object *line by line*, and a GeoPackage or Excel file has a newline byte every
few hundred bytes, so a 60 MB file becomes about 250,000 tiny chunks, and each one is handed to a worker thread
and back. Measured here: 24 seconds for 60 MB with no network involved, and minutes for the file sizes the
tracks compiler produces. The tool had finished long before; the browser was waiting on the copy.

``buffer_response`` sends the same bytes in 1 MiB chunks from an async generator (no thread hop per chunk) and
sets ``Content-Length`` so the browser knows the size up front. The same 60 MB goes out in about 0.01 seconds.
"""
import io
from typing import AsyncIterator, Mapping, Optional

from starlette.responses import StreamingResponse

CHUNK_BYTES = 1024 * 1024


async def _iter_chunks(buffer: io.BytesIO, chunk_bytes: int) -> AsyncIterator[bytes]:
    while True:
        chunk = buffer.read(chunk_bytes)
        if not chunk:
            return
        yield chunk


def buffer_response(
    buffer: io.BytesIO,
    media_type: str,
    headers: Optional[Mapping[str, str]] = None,
    chunk_bytes: int = CHUNK_BYTES,
) -> StreamingResponse:
    """Download response for an in-memory file. ``headers`` (e.g. Content-Disposition) are passed through as given."""
    buffer.seek(0, io.SEEK_END)
    size = buffer.tell()
    buffer.seek(0)
    return StreamingResponse(
        _iter_chunks(buffer, chunk_bytes),
        media_type=media_type,
        headers={**(headers or {}), 'Content-Length': str(size)},
    )
