from __future__ import annotations

import re
import typing
from concurrent.futures import Future

from ...packages.urllib3.contrib.webextensions.sse import ServerSentEvent, ServerSideEventExtensionFromHTTP

if typing.TYPE_CHECKING:
    import asyncio

    from ...packages.urllib3 import HTTPResponse
    from ._async._sse import ASGISSEExtension


# CRLF is one line ending, even when followed by a different kind of line ending.
_EVENT_END = re.compile(rb"(?:\r\n|\r(?!\n)|\n){2}")


class _SSEParser:
    """Frame complete events before decoding UTF-8 so chunks can split a character."""

    def __init__(self) -> None:
        self.buffer = bytearray()
        self._search_from = 0
        self._at_start = True
        self._last_event_id: str | None = None

    def next_payload(self, raw: bool) -> ServerSentEvent | str | None:
        while True:
            boundary = _EVENT_END.search(self.buffer, self._search_from)
            if boundary is None:
                # A delimiter spanning chunks can start up to three bytes back.
                self._search_from = max(0, len(self.buffer) - 3)
                return None

            encoding = "utf-8-sig" if self._at_start else "utf-8"
            block = self.buffer[: boundary.start()].decode(encoding, errors="replace")
            del self.buffer[: boundary.end()]
            self._at_start = False
            self._search_from = 0

            # Ignore blank lines, including a split LF after a terminating CR.
            block = block.lstrip("\r\n")
            event = self._parse_event(block)
            if event is not None:
                return block + "\n\n" if raw else event

    def _parse_event(self, raw_event: str) -> ServerSentEvent | None:
        """Parse a raw SSE event block into a ServerSentEvent."""
        kwargs: dict[str, typing.Any] = {}
        data_lines: list[str] | None = None

        for line in re.split(r"\r\n?|\n", raw_event):
            if not line or line.startswith(":"):
                continue
            key, _, value = line.partition(":")
            if key not in {"event", "data", "retry", "id"}:
                continue
            if value.startswith(" "):
                value = value[1:]
            if key == "data" and "data" in kwargs:
                if data_lines is None:
                    data_lines = [kwargs["data"]]
                data_lines.append(value)
                continue
            if key == "id":
                if "\u0000" in value:
                    continue
            if key == "retry":
                try:
                    value = int(value)  # type: ignore[assignment]
                except (ValueError, TypeError):
                    continue
            kwargs[key] = value

        if not kwargs:
            return None

        if data_lines is not None:
            kwargs["data"] = "\n".join(data_lines)

        if "id" not in kwargs and self._last_event_id is not None:
            kwargs["id"] = self._last_event_id

        event = ServerSentEvent(**kwargs)

        self._last_event_id = event.id

        return event


class WSGISSEExtension(ServerSideEventExtensionFromHTTP):
    """SSE extension for WSGI applications.

    Reads from a WSGI response iterator, buffers bytes, and parses SSE events.
    """

    def __init__(self, generator: typing.Generator[bytes, None, None]) -> None:
        self._generator = generator
        self._closed = False
        self._parser = _SSEParser()

    @property
    def closed(self) -> bool:
        return self._closed

    def next_payload(self, *, raw: bool = False) -> ServerSentEvent | str | None:
        """Read and parse the next SSE event from the WSGI response.
        Returns None when the stream ends."""
        if self._closed:
            raise OSError("The SSE extension is closed")

        while True:
            event = self._parser.next_payload(raw)
            if event is not None:
                return event

            chunk = next(self._generator, None)
            if chunk is None:
                self._closed = True
                return None
            self._parser.buffer.extend(chunk)

    def close(self) -> None:
        """Close the stream and release resources."""
        if self._closed:
            return

        self._closed = True

        if hasattr(self._generator, "close"):
            self._generator.close()

    def start(self, response: HTTPResponse) -> None:
        raise NotImplementedError


class ThreadASGISSEExtension(ServerSideEventExtensionFromHTTP):
    """Synchronous SSE extension wrapping an async ASGISSEExtension.

    Delegates all operations to the async extension on a background event loop,
    blocking the calling thread via concurrent.futures.Future.
    """

    def __init__(self, async_ext: ASGISSEExtension, loop: asyncio.AbstractEventLoop) -> None:
        self._async_ext = async_ext
        self._loop = loop

    @property
    def closed(self) -> bool:
        return self._async_ext.closed

    def next_payload(self, *, raw: bool = False) -> ServerSentEvent | str | None:
        """Block until the next SSE event arrives from the ASGI app."""
        future: Future[ServerSentEvent | str | None] = Future()

        async def _do() -> None:
            try:
                result = await self._async_ext.next_payload(raw=raw)
                future.set_result(result)
            except Exception as e:
                future.set_exception(e)

        self._loop.call_soon_threadsafe(lambda: self._loop.create_task(_do()))
        return future.result()

    def start(self, response: HTTPResponse) -> None:
        raise NotImplementedError

    def close(self) -> None:
        """Close the SSE stream and clean up."""
        future: Future[None] = Future()

        async def _do() -> None:
            try:
                await self._async_ext.close()
                future.set_result(None)
            except Exception as e:
                future.set_exception(e)

        self._loop.call_soon_threadsafe(lambda: self._loop.create_task(_do()))
        future.result()
