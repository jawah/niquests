from __future__ import annotations

import asyncio
import contextlib
import typing

from ....packages.urllib3.contrib.webextensions._async.sse import AsyncServerSideEventExtensionFromHTTP
from ....packages.urllib3.contrib.webextensions.sse import ServerSentEvent
from .._sse import _SSEParser

if typing.TYPE_CHECKING:
    from ....typing import ASGIReceive


class ASGISSEExtension(AsyncServerSideEventExtensionFromHTTP):
    """Async SSE extension for ASGI applications.

    Runs the ASGI app as a normal HTTP streaming request and parses
    SSE events from the response body chunks.
    """

    def __init__(self) -> None:
        self._closed = False
        self._parser = _SSEParser()
        self._response_queue: asyncio.Queue[dict[str, typing.Any] | BaseException | None] | None = None
        self._response_complete: asyncio.Event | None = None
        self._task: asyncio.Task[None] | None = None

    async def start(  # type: ignore[override]
        self,
        app: typing.Any,
        scope: dict[str, typing.Any],
        receive: ASGIReceive,
        response_complete: asyncio.Event,
    ) -> dict[str, typing.Any]:
        """Start the ASGI app and wait for http.response.start.

        Returns the response start message (with status and headers).
        """
        queue: asyncio.Queue[dict[str, typing.Any] | BaseException | None] = asyncio.Queue()
        self._response_queue = queue
        self._response_complete = response_complete

        async def send(message: dict[str, typing.Any]) -> None:
            await queue.put(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                response_complete.set()

        def on_exit(task: asyncio.Task[None]) -> None:
            queue.put_nowait(None if task.cancelled() else task.exception())

        self._task = asyncio.create_task(app(scope, receive, send))
        self._task.add_done_callback(on_exit)

        # Wait for http.response.start
        while True:
            message = await queue.get()
            if message is None or isinstance(message, BaseException):
                self._closed = True
                raise ConnectionError("ASGI app closed before sending response headers") from message
            if message["type"] == "http.response.start":
                return message

    @property
    def closed(self) -> bool:
        return self._closed

    async def next_payload(self, *, raw: bool = False) -> ServerSentEvent | str | None:
        """Read and parse the next SSE event from the ASGI response stream.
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
            self._parser.buffer.extend(chunk)

    async def _read_chunk(self) -> bytes | None:
        """Read the next body chunk from the ASGI response."""
        if self._response_queue is None:
            return None

        message = await self._response_queue.get()
        if message is None or isinstance(message, BaseException):
            self._closed = True
            raise ConnectionError("ASGI app exited before completing the event stream") from message
        if not message.get("more_body", False):
            # Drain any events in the last chunk without waiting for the app to exit.
            self._response_queue = None
        return message.get("body", b"")

    async def close(self) -> None:
        """Close the SSE stream and clean up the app task."""
        if self._closed:
            return

        self._closed = True

        if self._response_complete is not None and self._response_complete.is_set():
            return

        if self._task is not None and not self._task.done():
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
