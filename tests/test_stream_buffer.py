"""buffer_response: an in-memory file goes out whole, in large chunks, with its size declared."""
import asyncio
import importlib.util
import io
import os
import unittest
from pathlib import Path

try:
    import starlette  # noqa: F401
except ImportError:  # pragma: no cover
    starlette = None

MODULE = Path(__file__).resolve().parents[1] / 'src' / 'toolbox' / 'utils' / 'streaming.py'


def _load():
    # Loaded by path so the test does not pull in the whole toolbox package (geopandas, database models...).
    spec = importlib.util.spec_from_file_location('streaming_under_test', MODULE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _serve(response):
    sent = []

    async def receive():
        await asyncio.sleep(3600)

    async def send(message):
        sent.append(message)

    await response({'type': 'http', 'asgi': {'spec_version': '2.4'}, 'method': 'GET', 'headers': []}, receive, send)
    return sent


@unittest.skipIf(starlette is None, 'starlette is not installed')
class BufferResponse(unittest.TestCase):
    def test_sends_every_byte_in_large_chunks_with_content_length(self):
        streaming = _load()
        # Random bytes are full of newlines, which is what made the old line-by-line iteration so slow.
        data = os.urandom(5 * 1024 * 1024 + 123)
        response = streaming.buffer_response(io.BytesIO(data), 'application/octet-stream', {'X-Extra': 'kept'})
        sent = asyncio.run(_serve(response))

        start = next(m for m in sent if m['type'] == 'http.response.start')
        headers = {k.decode().lower(): v.decode() for k, v in start['headers']}
        self.assertEqual(headers['content-length'], str(len(data)))
        self.assertEqual(headers['x-extra'], 'kept')

        bodies = [m['body'] for m in sent if m['type'] == 'http.response.body' and m.get('body')]
        self.assertEqual(b''.join(bodies), data)
        self.assertLessEqual(len(bodies), 8)  # 5 MiB in 1 MiB chunks, not hundreds of thousands of lines

    def test_empty_buffer_is_a_valid_empty_download(self):
        streaming = _load()
        sent = asyncio.run(_serve(streaming.buffer_response(io.BytesIO(b''), 'application/octet-stream')))
        start = next(m for m in sent if m['type'] == 'http.response.start')
        self.assertIn((b'content-length', b'0'), start['headers'])

    def test_reads_from_the_start_even_if_the_buffer_was_left_at_the_end(self):
        streaming = _load()
        buffer = io.BytesIO(b'abcdef')
        buffer.seek(0, io.SEEK_END)
        sent = asyncio.run(_serve(streaming.buffer_response(buffer, 'text/plain')))
        self.assertEqual(b''.join(m['body'] for m in sent if m['type'] == 'http.response.body'), b'abcdef')


if __name__ == '__main__':
    unittest.main()
