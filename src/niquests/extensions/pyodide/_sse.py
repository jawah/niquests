from __future__ import annotations

import typing

from pyodide.ffi import run_sync  # type: ignore[import]
from pyodide.http import pyfetch  # type: ignore[import]

from ...packages.urllib3.contrib.webextensions.sse import ServerSentEvent, ServerSideEventExtensionFromHTTP
from ..sgi._sse import _SSEParser
from . import _body_length, _check_length, _read_error

if typing.TYPE_CHECKING:
    from ...packages.urllib3 import HTTPResponse


class PyodideSSEExtension(ServerSideEventExtensionFromHTTP):
    """Read Fetch chunks over JSPI and feed the shared SSE parser."""

    def __init__(self, url: str, headers: dict[str, str] | None = None) -> None:
        self._closed = False
        self._parser = _SSEParser()
        self._received = 0
        self._reader: typing.Any = None

        fetch_options: dict[str, typing.Any] = {
            "method": "GET",
            "headers": {
                "Accept": "text/event-stream",
                "Cache-Control": "no-store",
                **(headers or {}),
            },
        }

        js_response = run_sync(pyfetch(url, **fetch_options))

        self.response = js_response
        self._expected_length = _body_length(js_response, js_response.headers)
        body = js_response.js_response.body
        if js_response.status == 200 and body:
            self._reader = body.getReader()

    @property
    def closed(self) -> bool:
        return self._closed

    def _read_chunk(self) -> bytes | None:
        """Read the next chunk from the ReadableStream, blocking via JSPI."""
        if self._reader is None:
            return None

        try:
            result = run_sync(self._reader.read())
        except Exception as e:
            self.close()
            raise _read_error(e, None) from e

        if result.done:
            self.close()
            _check_length(self._expected_length, self._received)
            return None
        value = result.value
        if value is not None:
            return bytes(value.to_py())
        return None  # Defensive: Fetch yields a Uint8Array until EOF.

    def next_payload(self, *, raw: bool = False) -> ServerSentEvent | str | None:
        """Read and parse the next SSE event from the stream.
        Returns None when the stream ends."""
        if self._closed:
            raise OSError("The SSE extension is closed")

        while True:
            event = self._parser.next_payload(raw)
            if event is not None:
                return event

            chunk = self._read_chunk()
            if chunk is None:
                self._closed = True
                return None
            self._received += len(chunk)
            self._parser.buffer.extend(chunk)

    def start(self, response: HTTPResponse) -> None:
        raise NotImplementedError

    def close(self) -> None:
        """Close the stream and release resources."""
        if self._closed:
            return

        self._closed = True

        if self._reader is not None:
            try:
                run_sync(self._reader.cancel())
            except Exception:
                pass
            self._reader = None
