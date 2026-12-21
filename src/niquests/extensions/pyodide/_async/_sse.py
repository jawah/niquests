from __future__ import annotations

import typing

from pyodide.http import pyfetch  # type: ignore[import]

from ....packages.urllib3.contrib.webextensions._async.sse import AsyncServerSideEventExtensionFromHTTP
from ....packages.urllib3.contrib.webextensions.sse import ServerSentEvent
from ...sgi._sse import _SSEParser
from .. import _body_length, _check_length, _read_error


class AsyncPyodideSSEExtension(AsyncServerSideEventExtensionFromHTTP):
    """Feed asynchronous Fetch chunks to the shared SSE parser."""

    def __init__(self) -> None:
        self._closed = False
        self._parser = _SSEParser()
        self._received = 0
        self._reader: typing.Any = None

    async def start(self, url: str, headers: dict[str, str] | None = None) -> None:  # type: ignore[override]
        """Open the SSE stream via pyfetch."""
        fetch_options: dict[str, typing.Any] = {
            "method": "GET",
            "headers": {
                "Accept": "text/event-stream",
                "Cache-Control": "no-store",
                **(headers or {}),
            },
        }

        js_response = await pyfetch(url, **fetch_options)

        self.response = js_response
        self._expected_length = _body_length(js_response, js_response.headers)
        body = js_response.js_response.body
        if js_response.status == 200 and body:
            self._reader = body.getReader()

    @property
    def closed(self) -> bool:
        return self._closed

    async def _read_chunk(self) -> bytes | None:
        """Read the next chunk from the ReadableStream."""
        if self._reader is None:
            return None

        try:
            result = await self._reader.read()
        except Exception as e:
            await self.close()
            raise _read_error(e, None) from e

        if result.done:
            await self.close()
            _check_length(self._expected_length, self._received)
            return None
        value = result.value
        if value is not None:
            return bytes(value.to_py())
        return None  # Defensive: Fetch yields a Uint8Array until EOF.

    async def next_payload(self, *, raw: bool = False) -> ServerSentEvent | str | None:
        """Read and parse the next SSE event from the stream.
        Returns None when the stream ends."""
        if self._closed:
            raise OSError("The SSE extension is closed")

        while True:
            event = self._parser.next_payload(raw)
            if event is not None:
                return event

            chunk = await self._read_chunk()
            if chunk is None:
                self._closed = True
                return None
            self._received += len(chunk)
            self._parser.buffer.extend(chunk)

    async def close(self) -> None:
        """Close the stream and release resources."""
        if self._closed:
            return

        self._closed = True

        if self._reader is not None:
            try:
                await self._reader.cancel()
            except Exception:
                pass
            self._reader = None
