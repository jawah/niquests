from __future__ import annotations

import time
import typing
from datetime import timedelta

from pyodide.http import pyfetch  # type: ignore[import]

from ...._constant import DEFAULT_RETRIES
from ....adapters import AsyncBaseAdapter
from ....exceptions import ConnectionError, ConnectTimeout, ReadTimeout
from ....models import AsyncResponse, PreparedRequest, Response
from ....packages.urllib3._async.response import AsyncHTTPResponse as BaseHTTPResponse
from ....packages.urllib3.contrib.ssa._timeout import timeout as asyncio_timeout
from ....packages.urllib3.exceptions import MaxRetryError
from ....packages.urllib3.response import BytesQueueBuffer
from ....packages.urllib3.util import Timeout as TimeoutSauce
from ....packages.urllib3.util.retry import Retry
from ....structures import CaseInsensitiveDict
from ....utils import _swap_context, get_encoding_from_headers
from .. import _body_chunk, _body_length, _check_length, _read_body, _read_error

if typing.TYPE_CHECKING:
    from ....typing import ProxyType, RetryType, TLSClientCertType, TLSVerifyType


class _AsyncPyodideRawIO:
    """
    Async file-like wrapper around Pyodide Fetch response for true streaming.

    This class uses the JavaScript ReadableStream API through Pyodide to provide
    genuine streaming support without buffering the entire response in memory.
    """

    def __init__(
        self,
        js_response: typing.Any,  # JavaScript Response object
        timeout: float | None = None,
        signal: typing.Any = None,
        expected_length: int | None = None,
    ) -> None:
        self._js_response = js_response
        self._signal = signal
        self._expected_length = expected_length
        self._received = 0
        self._timeout = timeout
        self._buffer = BytesQueueBuffer()
        self._closed = False
        self._finished = False
        self._reader: typing.Any = None  # JavaScript ReadableStreamDefaultReader
        self.headers: dict[str, str] = {}
        self.extension: typing.Any = None

    async def _ensure_reader(self) -> None:
        """Initialize the stream reader if not already done."""
        if self._reader is None and self._js_response is not None:
            body = self._js_response.body
            if body:
                self._reader = body.getReader()

    async def read(self, amt: int | None = None, decode_content: bool = True) -> bytes:
        """
        Read up to `amt` bytes from the response stream.

        When `amt` is None, reads the entire remaining response.
        """
        if self._closed:
            return self._buffer.get(len(self._buffer)) if len(self._buffer) > 0 else b""

        if self._finished:
            return b""

        if amt is None or amt < 0:
            # Read everything remaining
            async for chunk in self._stream_chunks():
                self._buffer.put(chunk)
            self._finished = True
            return self._buffer.get(len(self._buffer)) if len(self._buffer) > 0 else b""

        # Read until we have enough bytes or stream ends
        while len(self._buffer) < amt and not self._finished:
            chunk = await self._get_next_chunk()  # type: ignore[assignment]
            if chunk is None:
                self._finished = True
                break
            self._buffer.put(chunk)

        if len(self._buffer) == 0:
            return b""

        return self._buffer.get(min(amt, len(self._buffer)))

    async def _get_next_chunk(self) -> bytes | None:
        """Read the next chunk from the JavaScript ReadableStream."""
        await self._ensure_reader()

        if self._reader is None:
            return None

        try:
            if self._timeout is not None:
                async with asyncio_timeout(self._timeout):
                    result = await self._reader.read()
            else:
                result = await self._reader.read()
        except Exception as e:
            raise _read_error(e, self._signal) from e

        if result.done:
            _check_length(self._expected_length, self._received)
            return None

        value = result.value
        if value is not None:
            chunk = bytes(value.to_py())
            self._received += len(chunk)
            return chunk
        return None  # Defensive: Fetch yields a Uint8Array until EOF.

    async def _stream_chunks(self) -> typing.AsyncGenerator[bytes, None]:
        """Async generator that yields chunks from the stream."""
        await self._ensure_reader()

        if self._reader is None:
            return

        while True:
            chunk = await self._get_next_chunk()
            if chunk is None:
                break
            yield chunk

    def stream(self, amt: int, decode_content: bool = True) -> typing.AsyncGenerator[bytes, None]:
        """Return an async generator that yields chunks of `amt` bytes."""
        return self._async_stream(amt)

    async def _async_stream(self, amt: int) -> typing.AsyncGenerator[bytes, None]:
        """Internal async generator for streaming."""
        while True:
            chunk = await self.read(amt)
            if not chunk:
                break
            yield chunk

    async def close(self) -> None:
        """Close the stream and release resources."""
        self._closed = True
        if self._reader is not None:
            try:
                await self._reader.cancel()
            except Exception:
                pass
        self._reader = None
        self._js_response = None

    def __aiter__(self) -> typing.AsyncIterator[bytes]:
        return self

    async def __anext__(self) -> bytes:
        chunk = await self.read(8192)
        if not chunk:
            raise StopAsyncIteration
        return chunk


class AsyncPyodideAdapter(AsyncBaseAdapter):
    """Async adapter for making HTTP requests in Pyodide using the native pyfetch API."""

    def __init__(self, max_retries: RetryType = DEFAULT_RETRIES) -> None:
        """
        Initialize the async Pyodide adapter.

        :param max_retries: Maximum number of retries for requests.
        """
        super().__init__()

        if isinstance(max_retries, Retry):
            self.max_retries = max_retries
        else:
            self.max_retries = Retry.from_int(max_retries)

    def __repr__(self) -> str:
        return "<AsyncPyodideAdapter WASM/>"

    async def send(
        self,
        request: PreparedRequest,
        stream: bool = False,
        timeout: int | float | tuple | TimeoutSauce | None = None,
        verify: TLSVerifyType = True,
        cert: TLSClientCertType | None = None,
        proxies: ProxyType | None = None,
        on_post_connection: typing.Callable[[typing.Any], typing.Awaitable[None]] | None = None,
        on_upload_body: typing.Callable[[int, int | None, bool, bool], typing.Awaitable[None]] | None = None,
        on_early_response: typing.Callable[[Response], typing.Awaitable[None]] | None = None,
        multiplexed: bool = False,
    ) -> AsyncResponse:
        """Send a PreparedRequest using Pyodide's pyfetch (JavaScript Fetch API)."""
        if isinstance(timeout, tuple):
            if len(timeout) == 3:
                timeout = timeout[2] or timeout[0]  # prefer total, fallback connect
            else:
                timeout = timeout[0]  # use connect
        elif isinstance(timeout, TimeoutSauce):
            timeout = timeout.total or timeout.connect_timeout

        retries = self.max_retries
        method = request.method or "GET"
        start = time.time()

        while True:
            try:
                response = await self._do_send(request, stream, timeout)
            except Exception as err:
                # The server already answered. Do not replay an upload on a failed read.
                if isinstance(err, (ConnectionError, ReadTimeout)) and err.response is not None:
                    raise
                retries = retries.increment(method, request.url, error=err)
                await retries.async_sleep()
                continue

            # We rely on the urllib3 implementation for retries
            # so we basically mock a response to get it to work
            base_response = BaseHTTPResponse(
                body=b"",
                headers=response.headers,
                status=response.status_code,
                request_method=request.method,
                request_url=request.url,
            )

            # Check if we should retry based on status code
            has_retry_after = bool(response.headers.get("Retry-After"))

            if retries.is_retry(method, response.status_code, has_retry_after):
                try:
                    retries = retries.increment(method, request.url, response=base_response)
                except MaxRetryError:
                    if retries.raise_on_status:
                        raise
                    return response

                await retries.async_sleep(base_response)
                continue

            response.elapsed = timedelta(seconds=time.time() - start)
            return response

    async def _do_send(
        self,
        request: PreparedRequest,
        stream: bool,
        timeout: int | float | None,
    ) -> AsyncResponse:
        """Perform the actual request using Pyodide's pyfetch."""
        url = request.url or ""
        scheme = url.split("://")[0].lower() if "://" in url else ""

        # WebSocket: delegate to browser native WebSocket API
        if scheme in ("ws", "wss"):
            return await self._do_send_ws(request, url, timeout)

        # SSE: delegate to pyfetch streaming + manual SSE parsing
        if scheme in ("sse", "psse"):
            return await self._do_send_sse(request, url, scheme)

        # Prepare headers
        headers_dict: dict[str, str] = {}
        if request.headers:
            for key, value in request.headers.items():
                # Skip headers that browsers don't allow to be set
                if key.lower() not in ("host", "content-length", "connection", "transfer-encoding"):
                    headers_dict[key if isinstance(key, str) else key.decode("latin-1")] = (
                        value if isinstance(value, str) else value.decode("latin-1")
                    )

        # Prepare body
        body = request.body
        if body is not None:
            if isinstance(body, (str, memoryview)):
                body = _body_chunk(body)
            elif hasattr(body, "__aiter__"):
                body = b"".join([_body_chunk(chunk) async for chunk in body])  # type: ignore[union-attr]
            elif isinstance(body, typing.Iterable) and not isinstance(body, (bytes, bytearray)):
                body = b"".join(_body_chunk(chunk) for chunk in body)

        # Build fetch options
        fetch_options: dict[str, typing.Any] = {
            "method": request.method or "GET",
            "headers": headers_dict,
        }

        if body:
            fetch_options["body"] = body

        # Use AbortSignal.timeout() for timeout — the browser-native mechanism.
        # asyncio_timeout cannot interrupt a single JS Promise await.
        signal = None

        if timeout is not None:
            from js import AbortSignal  # type: ignore[import]

            signal = AbortSignal.timeout(int(timeout * 1000))

        try:
            js_response = await pyfetch(request.url, signal=signal, **fetch_options)
        except Exception as e:
            err_str = str(e).lower()
            if "abort" in err_str or "timeout" in err_str or "timed out" in err_str:
                raise ConnectTimeout(f"Connection to {request.url} timed out") from e
            raise ConnectionError(f"Failed to fetch {request.url}: {e}") from e

        return await self._build_response(request, js_response, stream, timeout, signal)

    async def _build_response(
        self,
        request: PreparedRequest,
        js_response: typing.Any,
        stream: bool,
        timeout: int | float | None,
        signal: typing.Any,
        extension: typing.Any = None,
    ) -> AsyncResponse:
        # Parse response headers
        response_headers: dict[str, str] = {}
        try:
            # Pyodide's FetchResponse has headers as a dict-like object
            if hasattr(js_response, "headers"):
                js_headers = js_response.headers
                if hasattr(js_headers, "items"):
                    for key, value in js_headers.items():
                        response_headers[key if isinstance(key, str) else key.decode("latin-1")] = (
                            value if isinstance(value, str) else value.decode("latin-1")
                        )
                elif hasattr(js_headers, "entries"):  # Defensive: older JS Headers interface.
                    # JavaScript Headers.entries() returns an iterator
                    for entry in js_headers.entries():
                        response_headers[entry[0]] = entry[1]
        except Exception:  # Defensive: inaccessible Fetch headers.
            pass

        # Build response object
        response = Response()
        response.status_code = js_response.status
        response.headers = CaseInsensitiveDict(response_headers)
        response.request = request
        response.url = request.url if extension is not None else js_response.url or request.url
        response.encoding = get_encoding_from_headers(response_headers)

        # Try to get status text
        try:
            response.reason = js_response.status_text or ""
        except Exception:  # Defensive: missing Fetch status text.
            response.reason = ""

        expected = _body_length(js_response, response.headers, request.method)
        if extension is not None and response.status_code in (200, 204):
            raw_io = _AsyncPyodideRawIO(None)
            raw_io.extension = extension
            raw_io.headers = response_headers
            response.raw = raw_io  # type: ignore
        elif stream:
            # For streaming: set up async raw IO using the JS Response object
            # This provides true streaming without buffering entire response
            raw_io = _AsyncPyodideRawIO(js_response.js_response, timeout, signal, expected)
            raw_io.headers = response_headers
            response.raw = raw_io  # type: ignore
            response._content = False  # type: ignore[assignment]
            response._content_consumed = False
        else:
            # For non-streaming: get full response body
            try:
                if timeout is not None:
                    async with asyncio_timeout(timeout):
                        response_body = await _read_body(js_response)
                else:
                    response_body = await _read_body(js_response)
            except Exception as e:
                raise _read_error(e, signal, response) from e
            _check_length(expected, len(response_body), response)

            response._content = response_body
            raw_io = _AsyncPyodideRawIO(None, timeout)
            raw_io.headers = response_headers
            response.raw = raw_io  # type: ignore

        _swap_context(response)

        return response  # type: ignore[return-value]

    async def _do_send_ws(self, request: PreparedRequest, url: str, timeout: int | float | None) -> AsyncResponse:
        """Handle WebSocket connections via browser native WebSocket API."""
        from ._ws import AsyncPyodideWebSocketExtension

        ext = AsyncPyodideWebSocketExtension()

        try:
            await ext.start(url, timeout)
        except TimeoutError as e:
            raise ConnectTimeout(f"WebSocket connection to {url} timed out") from e
        except Exception as e:
            raise ConnectionError(f"WebSocket connection to {url} failed: {e}") from e

        response = Response()
        response.status_code = 101
        response.headers = CaseInsensitiveDict({"upgrade": "websocket", "connection": "upgrade"})
        response.request = request
        response.url = url
        response.reason = "Switching Protocols"

        raw_io = _AsyncPyodideRawIO(None)
        raw_io.extension = ext
        response.raw = raw_io  # type: ignore
        response._content = b""

        _swap_context(response)

        return response  # type: ignore[return-value]

    async def _do_send_sse(self, request: PreparedRequest, url: str, scheme: str) -> AsyncResponse:
        """Handle SSE connections via pyfetch streaming + manual parsing."""
        from ._sse import AsyncPyodideSSEExtension

        http_url = url.replace("sse://", "https://", 1) if scheme == "sse" else url.replace("psse://", "http://", 1)

        # Pass through user-provided headers
        headers_dict: dict[str, str] = {}
        if request.headers:
            for key, value in request.headers.items():
                if key.lower() not in ("host", "content-length", "connection"):
                    headers_dict[key if isinstance(key, str) else key.decode("latin-1")] = (
                        value if isinstance(value, str) else value.decode("latin-1")
                    )

        ext = AsyncPyodideSSEExtension()

        try:
            await ext.start(http_url, headers=headers_dict)
        except Exception as e:
            raise ConnectionError(f"SSE connection to {url} failed: {e}") from e

        return await self._build_response(request, ext.response, False, None, None, ext)

    async def close(self) -> None:
        """Clean up adapter resources."""
        pass


__all__ = ("AsyncPyodideAdapter",)
