from __future__ import annotations

import time
import typing
from datetime import timedelta

from pyodide.ffi import run_sync  # type: ignore[import]
from pyodide.http import pyfetch  # type: ignore[import]

from ..._constant import DEFAULT_RETRIES
from ...adapters import BaseAdapter
from ...exceptions import ConnectionError, ConnectTimeout, ReadTimeout
from ...models import PreparedRequest, Response
from ...packages.urllib3.exceptions import MaxRetryError
from ...packages.urllib3.response import BytesQueueBuffer
from ...packages.urllib3.response import HTTPResponse as BaseHTTPResponse
from ...packages.urllib3.util import Timeout as TimeoutSauce
from ...packages.urllib3.util.retry import Retry
from ...structures import CaseInsensitiveDict
from ...utils import get_encoding_from_headers

if typing.TYPE_CHECKING:
    from ...typing import ProxyType, RetryType, TLSClientCertType, TLSVerifyType


def _body_length(fetch: typing.Any, headers: typing.Mapping[str, str], method: str | None = None) -> int | None:
    length = headers.get("content-length")
    if not length or not length.isdecimal() or method == "HEAD" or fetch.status in (204, 205, 304):
        return None

    # Fetch decodes content codings. CORS can expose the wire length while hiding
    # Content-Encoding, so a shorter decoded body alone cannot prove truncation.
    encoding = headers.get("content-encoding")
    if encoding is None and fetch.js_response.type == "cors":
        exposed = headers.get("access-control-expose-headers", "")
        if not {"*", "content-encoding"}.intersection(name.strip().lower() for name in exposed.split(",")):
            return None
    elif encoding and encoding.lower() != "identity":
        return None
    return int(length)


def _check_length(expected: int | None, received: int, response: Response | None = None) -> None:
    # Firefox can report normal EOF even when a fixed-length transfer was cut short.
    if expected is not None and received < expected:
        raise ConnectionError(f"Incomplete response body: received {received} of {expected} bytes", response=response)


async def _read_body(fetch: typing.Any) -> bytes:
    # FetchResponse.bytes() can mask a rejected promise with an AttributeError.
    return bytes((await fetch.js_response.arrayBuffer()).to_py())


def _read_error(error: Exception, signal: typing.Any, response: Response | None = None) -> ConnectionError | ReadTimeout:
    if isinstance(error, TimeoutError) or (signal is not None and signal.aborted):
        return ReadTimeout("Read timed out while streaming Pyodide response", response=response)
    return ConnectionError(f"Failed to read Pyodide response: {error}", response=response)


def _body_chunk(chunk: typing.Any) -> bytes:
    if isinstance(chunk, str):
        return chunk.encode("utf-8")
    if isinstance(chunk, bytes):
        return chunk
    # Copy buffer exports as they are yielded, including reused or strided views.
    return memoryview(chunk).tobytes()


class _PyodideRawIO:
    """File-like wrapper around a Pyodide Fetch response with true streaming via JSPI.

    When constructed with a JS Response object, reads chunks incrementally from the
    JavaScript ReadableStream using ``run_sync(reader.read())`` per chunk.
    When constructed with preloaded content (non-streaming), serves from a memory buffer.
    """

    def __init__(
        self,
        js_response: typing.Any = None,
        preloaded_content: bytes | None = None,
        signal: typing.Any = None,
        expected_length: int | None = None,
    ) -> None:
        self._js_response = js_response
        self._signal = signal
        self._expected_length = expected_length
        self._received = 0
        self._buffer = BytesQueueBuffer()
        self._closed = False
        self._finished = preloaded_content is not None or js_response is None
        self._reader: typing.Any = None
        self.headers: dict[str, str] = {}
        self.extension: typing.Any = None

        if preloaded_content is not None:
            self._buffer.put(preloaded_content)

    def _ensure_reader(self) -> None:
        """Initialize the ReadableStream reader if not already done."""
        if self._reader is None and self._js_response is not None:
            body = self._js_response.body
            if body:
                self._reader = body.getReader()

    def _get_next_chunk(self) -> bytes | None:
        """Read the next chunk from the JS ReadableStream, blocking via JSPI."""
        self._ensure_reader()

        if self._reader is None:
            return None

        try:
            result = run_sync(self._reader.read())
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

    def read(
        self,
        amt: int | None = None,
        decode_content: bool = True,
    ) -> bytes:
        if self._closed:
            return self._buffer.get(len(self._buffer)) if len(self._buffer) > 0 else b""

        if self._finished:
            if len(self._buffer) == 0:
                return b""
            if amt is None or amt < 0:
                return self._buffer.get(len(self._buffer))
            return self._buffer.get(min(amt, len(self._buffer)))

        if amt is None or amt < 0:
            # Read everything remaining
            while True:
                chunk = self._get_next_chunk()
                if chunk is None:
                    break
                self._buffer.put(chunk)
            self._finished = True
            return self._buffer.get(len(self._buffer)) if len(self._buffer) > 0 else b""

        # Read until we have enough bytes or stream ends
        while len(self._buffer) < amt and not self._finished:
            chunk = self._get_next_chunk()
            if chunk is None:
                self._finished = True
                break
            self._buffer.put(chunk)

        if len(self._buffer) == 0:
            return b""

        return self._buffer.get(min(amt, len(self._buffer)))

    def stream(self, amt: int, decode_content: bool = True) -> typing.Generator[bytes, None, None]:
        """Iterate over chunks of the response."""
        while True:
            chunk = self.read(amt)
            if not chunk:
                break
            yield chunk

    def close(self) -> None:
        self._closed = True
        if self._reader is not None:
            try:
                run_sync(self._reader.cancel())
            except Exception:
                pass
        self._reader = None
        self._js_response = None

    def __iter__(self) -> typing.Iterator[bytes]:
        return self

    def __next__(self) -> bytes:
        chunk = self.read(8192)
        if not chunk:
            raise StopIteration
        return chunk


class PyodideAdapter(BaseAdapter):
    """Synchronous adapter for making HTTP requests in Pyodide using JSPI + pyfetch."""

    def __init__(self, max_retries: RetryType = DEFAULT_RETRIES) -> None:
        super().__init__()

        if isinstance(max_retries, Retry):
            self.max_retries = max_retries
        else:
            self.max_retries = Retry.from_int(max_retries)

    def __repr__(self) -> str:
        return "<PyodideAdapter WASM/>"

    def send(
        self,
        request: PreparedRequest,
        stream: bool = False,
        timeout: int | float | tuple | TimeoutSauce | None = None,
        verify: TLSVerifyType = True,
        cert: TLSClientCertType | None = None,
        proxies: ProxyType | None = None,
        on_post_connection: typing.Callable[[typing.Any], None] | None = None,
        on_upload_body: typing.Callable[[int, int | None, bool, bool], None] | None = None,
        on_early_response: typing.Callable[[Response], None] | None = None,
        multiplexed: bool = False,
    ) -> Response:
        """Send a PreparedRequest using Pyodide's pyfetch (synchronous via JSPI)."""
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
                response = self._do_send(request, stream, timeout)
            except Exception as err:
                # The server already answered. Do not replay an upload on a failed read.
                if isinstance(err, (ConnectionError, ReadTimeout)) and err.response is not None:
                    raise
                retries = retries.increment(method, request.url, error=err)

                retries.sleep()
                continue

            base_response = BaseHTTPResponse(
                body=b"",
                headers=response.headers,
                status=response.status_code,
                request_method=request.method,
                request_url=request.url,
            )

            has_retry_after = bool(response.headers.get("Retry-After"))

            if retries.is_retry(method, response.status_code, has_retry_after):
                try:
                    retries = retries.increment(method, request.url, response=base_response)
                except MaxRetryError:
                    if retries.raise_on_status:
                        raise
                    return response

                retries.sleep(base_response)
                continue

            response.elapsed = timedelta(seconds=time.time() - start)
            return response

    def _do_send(
        self,
        request: PreparedRequest,
        stream: bool,
        timeout: int | float | None,
    ) -> Response:
        """Perform the actual request using pyfetch made synchronous via JSPI."""
        url = request.url or ""
        scheme = url.split("://")[0].lower() if "://" in url else ""

        # WebSocket: delegate to browser native WebSocket API
        if scheme in ("ws", "wss"):
            return self._do_send_ws(request, url, timeout)

        # SSE: delegate to pyfetch streaming + manual SSE parsing
        if scheme in ("sse", "psse"):
            return self._do_send_sse(request, url, scheme)

        # Prepare headers
        headers_dict: dict[str, str] = {}
        if request.headers:
            for key, value in request.headers.items():
                if key.lower() not in ("host", "content-length", "connection", "transfer-encoding"):
                    headers_dict[key if isinstance(key, str) else key.decode("latin-1")] = (
                        value if isinstance(value, str) else value.decode("latin-1")
                    )

        # Prepare body
        body = request.body
        if body is not None:
            if isinstance(body, (str, memoryview)):
                body = _body_chunk(body)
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
        # run_sync cannot interrupt a JS Promise.
        signal = None

        if timeout is not None:
            from js import AbortSignal  # type: ignore[import]

            signal = AbortSignal.timeout(int(timeout * 1000))

        try:
            js_response = run_sync(pyfetch(request.url, signal=signal, **fetch_options))
        except Exception as e:
            err_str = str(e).lower()
            if "abort" in err_str or "timeout" in err_str or "timed out" in err_str:
                raise ConnectTimeout(f"Connection to {request.url} timed out") from e
            raise ConnectionError(f"Failed to fetch {request.url}: {e}") from e

        return self._build_response(request, js_response, stream, timeout, signal)

    def _build_response(
        self,
        request: PreparedRequest,
        js_response: typing.Any,
        stream: bool,
        timeout: int | float | None,
        signal: typing.Any,
        extension: typing.Any = None,
    ) -> Response:
        # Parse response headers
        response_headers: dict[str, str] = {}
        try:
            if hasattr(js_response, "headers"):
                js_headers = js_response.headers
                if hasattr(js_headers, "items"):
                    for key, value in js_headers.items():
                        response_headers[key if isinstance(key, str) else key.decode("latin-1")] = (
                            value if isinstance(value, str) else value.decode("latin-1")
                        )
                elif hasattr(js_headers, "entries"):  # Defensive: older JS Headers interface.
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

        try:
            response.reason = js_response.status_text or ""
        except Exception:  # Defensive: missing Fetch status text.
            response.reason = ""

        expected = _body_length(js_response, response.headers, request.method)
        if extension is not None and response.status_code in (200, 204):
            raw_io = _PyodideRawIO()
            raw_io.extension = extension
            raw_io.headers = response_headers
            response.raw = raw_io  # type: ignore
        elif stream:
            # Streaming: pass the underlying JS Response to the raw IO
            # so it can read chunks incrementally via run_sync(reader.read())
            raw_io = _PyodideRawIO(js_response=js_response.js_response, signal=signal, expected_length=expected)
            raw_io.headers = response_headers
            response.raw = raw_io  # type: ignore
            response._content = False  # type: ignore[assignment]
            response._content_consumed = False
        else:
            # Non-streaming: read full body upfront
            try:
                response_body: bytes = run_sync(_read_body(js_response))
            except Exception as e:
                raise _read_error(e, signal, response) from e
            _check_length(expected, len(response_body), response)

            raw_io = _PyodideRawIO(preloaded_content=response_body)
            raw_io.headers = response_headers
            response.raw = raw_io  # type: ignore
            response._content = response_body

        return response

    def _do_send_ws(self, request: PreparedRequest, url: str, timeout: int | float | None) -> Response:
        """Handle WebSocket connections via browser native WebSocket API."""
        from ._ws import PyodideWebSocketExtension

        try:
            ext = PyodideWebSocketExtension(url, timeout)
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

        raw_io = _PyodideRawIO()
        raw_io.extension = ext
        response.raw = raw_io  # type: ignore
        response._content = b""

        return response

    def _do_send_sse(self, request: PreparedRequest, url: str, scheme: str) -> Response:
        """Handle SSE connections via pyfetch streaming + manual parsing."""
        from ._sse import PyodideSSEExtension

        http_url = url.replace("sse://", "https://", 1) if scheme == "sse" else url.replace("psse://", "http://", 1)

        # Pass through user-provided headers
        headers_dict: dict[str, str] = {}
        if request.headers:
            for key, value in request.headers.items():
                if key.lower() not in ("host", "content-length", "connection"):
                    headers_dict[key if isinstance(key, str) else key.decode("latin-1")] = (
                        value if isinstance(value, str) else value.decode("latin-1")
                    )

        try:
            ext = PyodideSSEExtension(http_url, headers=headers_dict)
        except Exception as e:
            raise ConnectionError(f"SSE connection to {url} failed: {e}") from e

        return self._build_response(request, ext.response, False, None, None, ext)

    def close(self) -> None:
        """Clean up adapter resources."""
        pass


__all__ = ("PyodideAdapter",)
