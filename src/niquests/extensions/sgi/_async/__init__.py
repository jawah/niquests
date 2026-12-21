from __future__ import annotations

import asyncio
import contextlib
import threading
import typing
from concurrent.futures import Future

from ...._constant import DEFAULT_RETRIES
from ....adapters import AsyncBaseAdapter, BaseAdapter
from ....cookies import extract_cookies_to_jar
from ....exceptions import ConnectionError, ConnectTimeout, ReadTimeout
from ....models import AsyncResponse, PreparedRequest, Response
from ....packages.urllib3._async.response import AsyncHTTPResponse as BaseHTTPResponse
from ....packages.urllib3._collections import HTTPHeaderDict
from ....packages.urllib3.contrib.ssa._timeout import timeout as asyncio_timeout
from ....packages.urllib3.exceptions import MaxRetryError
from ....packages.urllib3.response import BytesQueueBuffer
from ....packages.urllib3.util import Timeout as TimeoutSauce
from ....packages.urllib3.util.retry import Retry
from ....structures import CaseInsensitiveDict
from ....utils import _swap_context

if typing.TYPE_CHECKING:
    from ....typing import ASGIApp, ASGIMessage, ASGIReceive, ProxyType, RetryType, TLSClientCertType, TLSVerifyType
    from ._sse import ASGISSEExtension
    from ._ws import ASGIWebSocketExtension


@contextlib.asynccontextmanager
async def _handshake(
    extension: ASGISSEExtension | ASGIWebSocketExtension, timeout: int | float | None
) -> typing.AsyncIterator[None]:
    try:
        async with asyncio_timeout(timeout):
            yield
    except asyncio.TimeoutError as exc:
        await extension.close()
        raise ConnectTimeout("Timed out waiting for the ASGI handshake") from exc
    except asyncio.CancelledError:
        await extension.close()
        raise


class _ASGIRawIO:
    """Async file-like wrapper around an ASGI response for true async streaming."""

    def __init__(
        self,
        response_queue: asyncio.Queue[ASGIMessage | Exception | None],
        response_complete: asyncio.Event,
        timeout: float | None = None,
    ) -> None:
        self._response_queue = response_queue
        self._response_complete = response_complete
        self._timeout = timeout
        self._buffer = BytesQueueBuffer()
        self._closed = False
        self._finished = False
        self._task: asyncio.Task | None = None
        self.headers: HTTPHeaderDict | None = None
        self.extension: typing.Any = None

    async def read(self, amt: int | None = None, decode_content: bool = True) -> bytes:
        while not self._closed and not self._finished and (amt is None or amt < 0 or len(self._buffer) < amt):
            chunk = await self._get_next_chunk()
            if chunk:
                self._buffer.put(chunk)

        if len(self._buffer) == 0:
            return b""

        if amt is None or amt < 0:
            return self._buffer.get(len(self._buffer))
        return self._buffer.get(min(amt, len(self._buffer)))

    async def _get_next_chunk(self) -> bytes:
        try:
            async with asyncio_timeout(self._timeout):
                message = await self._response_queue.get()
        except asyncio.TimeoutError:
            await self._cancel_task()
            raise ReadTimeout("Read timed out while streaming ASGI response")
        except asyncio.CancelledError:
            if not self._response_complete.is_set():
                await self._cancel_task()
            raise

        if message is None or isinstance(message, Exception):
            self._finished = True
            raise ConnectionError("ASGI app exited before completing the response body") from message

        # The app can continue doing background work after sending the final bytes.
        self._finished = not message.get("more_body", False)
        return message.get("body", b"")

    async def _async_iter_chunks(self) -> typing.AsyncGenerator[bytes]:
        while not self._closed and not self._finished:
            chunk = await self._get_next_chunk()
            if chunk:
                yield chunk

    async def _cancel_task(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    def stream(self, amt: int, decode_content: bool = True) -> typing.AsyncGenerator[bytes]:
        return self._async_stream(amt)

    async def _async_stream(self, amt: int) -> typing.AsyncGenerator[bytes]:
        while True:
            chunk = await self.read(amt)
            if not chunk:
                break
            yield chunk

    def close(self) -> None:
        self._closed = True
        self._response_complete.set()

    def __aiter__(self) -> typing.AsyncIterator[bytes]:
        return self._async_iter_self()

    async def _async_iter_self(self) -> typing.AsyncIterator[bytes]:
        async for chunk in self._async_iter_chunks():
            yield chunk

    async def __anext__(self) -> bytes:
        chunk = await self.read(8192)
        if not chunk:
            raise StopAsyncIteration
        return chunk


class _ASGIStreamRawIO(_ASGIRawIO):
    """Only streaming HTTP responses own a running ASGI application task."""

    async def close(self) -> None:  # type: ignore[override]
        complete = self._response_complete.is_set()
        super().close()
        if not complete:
            await self._cancel_task()


class AsyncServerGatewayInterface(AsyncBaseAdapter):
    """Adapter for making requests to ASGI applications directly."""

    def __init__(
        self,
        app: ASGIApp,
        raise_app_exceptions: bool = True,
        max_retries: RetryType = DEFAULT_RETRIES,
        lifespan_state: dict[str, typing.Any] | None = None,
    ) -> None:
        super().__init__()
        self.app = app
        self.raise_app_exceptions = raise_app_exceptions
        self._lifespan_state = lifespan_state

        if isinstance(max_retries, Retry):
            self.max_retries = max_retries
        else:
            self.max_retries = Retry.from_int(max_retries)

    def __repr__(self) -> str:
        return "<ASGIAdapter Native/>"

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
        """Send a PreparedRequest to the ASGI application."""
        if isinstance(timeout, tuple):
            if len(timeout) == 3:
                timeout = timeout[2] or timeout[0]  # prefer total, fallback connect
            else:
                timeout = timeout[0]  # use connect
        elif isinstance(timeout, TimeoutSauce):
            timeout = timeout.total or timeout.connect_timeout

        retries = self.max_retries
        method = request.method or "GET"

        while True:
            try:
                response = await self._do_send(request, stream, timeout)
            except asyncio.CancelledError:
                # Cancellation is also an Exception on Python 3.7. Never retry it.
                raise
            except Exception as err:
                try:
                    retries = retries.increment(method, request.url, error=err)
                except MaxRetryError:
                    raise

                await retries.async_sleep()
                continue

            # we rely on the urllib3 implementation for retries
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

            return response

    async def _do_send_ws(self, request: PreparedRequest, timeout: int | float | None) -> AsyncResponse:
        """Handle WebSocket requests via the ASGI websocket protocol."""
        from ._ws import ASGIWebSocketExtension

        scope = self._create_ws_scope(request)

        ext = ASGIWebSocketExtension()
        async with _handshake(ext, timeout):
            await ext.start(self.app, scope)

        response = Response()
        response.status_code = 101
        response.headers = CaseInsensitiveDict({"upgrade": "websocket"})
        response.request = request
        response.url = request.url

        raw_io = _ASGIRawIO(asyncio.Queue(), asyncio.Event())
        raw_io.extension = ext
        response.raw = raw_io  # type: ignore

        _swap_context(response)
        return response  # type: ignore

    async def _do_send_sse(
        self,
        request: PreparedRequest,
        timeout: int | float | None,
    ) -> AsyncResponse:
        """Handle SSE requests via ASGI HTTP streaming with SSE parsing."""
        from urllib.parse import urlparse

        from ._sse import ASGISSEExtension

        # Convert scheme: sse:// -> https://, psse:// -> http://
        parsed = urlparse(request.url)
        if parsed.scheme == "sse":
            http_scheme = "https"
        else:
            http_scheme = "http"

        # Build a modified request with http scheme for scope creation
        original_url = request.url
        request.url = request.url.replace(f"{parsed.scheme}://", f"{http_scheme}://", 1)  # type: ignore[union-attr,str-bytes-safe]

        try:
            scope, receive, response_complete = self._prepare_request(request)
        finally:
            request.url = original_url

        ext = ASGISSEExtension()
        async with _handshake(ext, timeout):
            start_message = await ext.start(self.app, scope, receive, response_complete)

        status_code = start_message["status"]
        response_headers = start_message.get("headers", [])
        headers_dict = HTTPHeaderDict((k.decode("latin-1"), v.decode("latin-1")) for k, v in response_headers)

        response = Response()
        response.status_code = status_code
        response.headers = CaseInsensitiveDict(headers_dict)
        response.request = request
        response.url = original_url
        response.encoding = response.headers.get("content-type", "utf-8")  # type: ignore[assignment]

        raw_io = _ASGIRawIO(asyncio.Queue(), asyncio.Event(), timeout)
        raw_io.headers = headers_dict
        raw_io.extension = ext
        response.raw = raw_io  # type: ignore
        extract_cookies_to_jar(response.cookies, request, response.raw)
        response._content = False
        response._content_consumed = False

        _swap_context(response)
        return response  # type: ignore

    async def _do_send(
        self,
        request: PreparedRequest,
        stream: bool,
        timeout: int | float | None,
    ) -> AsyncResponse:
        """Perform the actual ASGI request."""
        from urllib.parse import urlparse

        parsed = urlparse(request.url)

        if parsed.scheme in ("ws", "wss"):
            return await self._do_send_ws(request, timeout)

        if parsed.scheme in ("sse", "psse"):
            return await self._do_send_sse(request, timeout)

        scope, receive, response_complete = self._prepare_request(request)
        response_queue: asyncio.Queue[ASGIMessage | Exception | None] = asyncio.Queue()

        async def send_func(message: ASGIMessage) -> None:
            await response_queue.put(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                response_complete.set()

        async def run_app() -> None:
            error = None
            try:
                await self.app(scope, receive, send_func)
            except Exception as ex:
                if self.raise_app_exceptions:
                    error = ex
            finally:
                response_queue.put_nowait(error)

        if stream:
            return await self._stream_response(request, response_queue, response_complete, run_app, timeout)
        return await self._buffered_response(request, response_queue, response_complete, run_app, timeout)

    async def _stream_response(
        self,
        request: PreparedRequest,
        response_queue: asyncio.Queue[ASGIMessage | Exception | None],
        response_complete: asyncio.Event,
        run_app: typing.Callable[[], typing.Awaitable[None]],
        timeout: float | None,
    ) -> AsyncResponse:
        status_code: int | None = None
        response_headers: list[tuple[bytes, bytes]] = []

        task = asyncio.create_task(run_app())  # type: ignore[var-annotated,arg-type]

        try:
            # Wait for http.response.start with timeout
            async with asyncio_timeout(timeout):
                while True:
                    message = await response_queue.get()
                    if message is None or isinstance(message, Exception):
                        raise ConnectionError("ASGI app closed before sending response headers") from message
                    if message["type"] == "http.response.start":
                        status_code = message["status"]
                        response_headers = message.get("headers", [])
                        break

            headers_dict = HTTPHeaderDict((k.decode("latin-1"), v.decode("latin-1")) for k, v in response_headers)

            raw_io = _ASGIStreamRawIO(response_queue, response_complete, timeout)
            raw_io.headers = headers_dict
            raw_io._task = task

            response = Response()
            response.status_code = status_code
            response.headers = CaseInsensitiveDict(headers_dict)
            response.request = request
            response.url = request.url
            response.encoding = response.headers.get("content-type", "utf-8")  # type: ignore[assignment]
            response.raw = raw_io  # type: ignore
            extract_cookies_to_jar(response.cookies, request, response.raw)
            response._content = False
            response._content_consumed = False
            _swap_context(response)

            return response  # type: ignore

        except asyncio.TimeoutError:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            raise ConnectTimeout("Timed out waiting for ASGI response headers")

        except (asyncio.CancelledError, Exception):
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            raise

    async def _buffered_response(
        self,
        request: PreparedRequest,
        response_queue: asyncio.Queue[ASGIMessage | Exception | None],
        response_complete: asyncio.Event,
        run_app: typing.Callable[[], typing.Awaitable[None]],
        timeout: float | None,
    ) -> AsyncResponse:
        status_code: int | None = None
        response_headers: list[tuple[bytes, bytes]] = []
        body_chunks: list[bytes] = []

        task = asyncio.create_task(run_app())  # type: ignore[var-annotated,arg-type]

        try:
            async with asyncio_timeout(timeout):
                while True:
                    message = await response_queue.get()
                    if message is None or isinstance(message, Exception):
                        break
                    if message["type"] == "http.response.start":
                        status_code = message["status"]
                        response_headers = message.get("headers", [])
                    elif message["type"] == "http.response.body":
                        chunk = message.get("body", b"")
                        if chunk:
                            body_chunks.append(chunk)

                await task

        except asyncio.TimeoutError:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            raise ReadTimeout("Timed out reading ASGI response body")

        except (asyncio.CancelledError, Exception):
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            raise

        if isinstance(message, Exception):
            raise message

        headers_dict = HTTPHeaderDict((k.decode("latin-1"), v.decode("latin-1")) for k, v in response_headers)

        response = Response()
        response.status_code = status_code
        response.headers = CaseInsensitiveDict(headers_dict)
        response.request = request
        response.url = request.url
        response.encoding = response.headers.get("content-type", "utf-8")  # type: ignore[assignment]
        response._content = b"".join(body_chunks)
        response.raw = _ASGIRawIO(response_queue, response_complete, timeout)  # type: ignore
        response.raw.headers = headers_dict
        extract_cookies_to_jar(response.cookies, request, response.raw)

        _swap_context(response)

        return response  # type: ignore[return-value]

    def _prepare_request(self, request: PreparedRequest) -> tuple[dict, ASGIReceive, asyncio.Event]:
        """Build the HTTP scope and deliver the request body as the app reads it."""
        body = request.body or b""
        if isinstance(body, str):
            body = body.encode("utf-8")
        elif isinstance(body, bytearray):
            body = bytes(body)

        body_iter: typing.AsyncIterator[bytes | str] | typing.Iterator[bytes | str] | None = None
        if hasattr(body, "__aiter__"):
            body_iter = body.__aiter__()
        elif not isinstance(body, bytes):
            body_iter = iter(typing.cast("typing.Iterable[bytes | str]", body))

        request_complete = False
        response_complete = asyncio.Event()

        async def receive() -> ASGIMessage:
            nonlocal request_complete
            if request_complete:
                await response_complete.wait()
                return {"type": "http.disconnect"}

            if body_iter is not None:
                try:
                    if hasattr(body_iter, "__anext__"):
                        chunk = await body_iter.__anext__()
                    else:
                        chunk = next(body_iter)
                except (StopIteration, StopAsyncIteration):
                    request_complete = True
                    return {"type": "http.request", "body": b"", "more_body": False}
                if isinstance(chunk, str):
                    chunk = chunk.encode("utf-8")
                return {"type": "http.request", "body": chunk, "more_body": True}

            request_complete = True
            return {"type": "http.request", "body": body, "more_body": False}

        length = len(body) if isinstance(body, bytes) else None
        return self._create_scope(request, length), receive, response_complete

    def _create_scope(self, request: PreparedRequest, body_length: int | None) -> dict:
        from urllib.parse import unquote, urlparse

        parsed = urlparse(request.url)
        headers: list[tuple[bytes, bytes]] = []
        if request.headers:
            for key, value in request.headers.items():
                key = key if isinstance(key, str) else key.decode("latin-1")
                if key.lower() == "content-length" and body_length is not None:
                    value = str(body_length)
                headers.append(
                    (
                        key.lower().encode("latin-1"),
                        value.encode("latin-1") if isinstance(value, str) else value,
                    )
                )

        scope: dict[str, typing.Any] = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": request.method,
            "scheme": "http",
            "path": unquote(parsed.path) or "/",
            "query_string": (parsed.query or "").encode("latin-1"),  # type: ignore[union-attr]
            "root_path": "",
            "headers": headers,
            "server": (
                parsed.hostname or "localhost",
                parsed.port or (443 if parsed.scheme == "https" else 80),
            ),
        }

        # Include lifespan state if available (for frameworks like Starlette that use it)
        if self._lifespan_state is not None:
            scope["state"] = self._lifespan_state.copy()

        return scope

    def _create_ws_scope(self, request: PreparedRequest) -> dict:
        from urllib.parse import unquote, urlparse

        parsed = urlparse(request.url)
        headers: list[tuple[bytes, bytes]] = []
        if request.headers:
            for key, value in request.headers.items():
                key = key if isinstance(key, str) else key.decode("latin-1")
                headers.append(
                    (
                        key.lower().encode("latin-1"),
                        value.encode("latin-1") if isinstance(value, str) else value,
                    )
                )

        scheme = "wss" if parsed.scheme == "wss" else "ws"

        scope: dict[str, typing.Any] = {
            "type": "websocket",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "scheme": scheme,
            "path": unquote(parsed.path) or "/",
            "query_string": (parsed.query or "").encode("latin-1"),  # type: ignore[union-attr]
            "root_path": "",
            "headers": headers,
            "server": (
                parsed.hostname or "localhost",
                parsed.port or (443 if scheme == "wss" else 80),
            ),
        }

        if self._lifespan_state is not None:
            scope["state"] = self._lifespan_state.copy()

        return scope

    async def close(self) -> None:
        pass


class ThreadAsyncServerGatewayInterface(BaseAdapter):
    """Synchronous adapter for ASGI applications using a background event loop."""

    def __init__(
        self,
        app: ASGIApp,
        raise_app_exceptions: bool = True,
        max_retries: RetryType = DEFAULT_RETRIES,
    ) -> None:
        super().__init__()
        self.app = app
        self.raise_app_exceptions = raise_app_exceptions

        if isinstance(max_retries, Retry):
            self.max_retries = max_retries
        else:
            self.max_retries = Retry.from_int(max_retries)

        self._async_adapter: AsyncServerGatewayInterface | None = None
        self._loop: typing.Any = None  # asyncio.AbstractEventLoop
        self._thread: threading.Thread | None = None
        self._started = threading.Event()
        self._lifespan_task: asyncio.Task | None = None
        self._lifespan_receive_queue: asyncio.Queue[ASGIMessage] | None = None
        self._lifespan_startup_complete = threading.Event()
        self._lifespan_startup_failed: Exception | None = None
        self._lifespan_state: dict[str, typing.Any] = {}
        self._startup_lock: threading.Lock = threading.Lock()

    def __repr__(self) -> str:
        return "<ASGIAdapter Thread/>"

    def _ensure_loop_running(self) -> None:
        """Start the background event loop thread if not already running."""
        with self._startup_lock:
            if self._thread is not None and self._thread.is_alive():
                return

            import asyncio

            def run_loop() -> None:
                self._loop = asyncio.new_event_loop()
                asyncio.set_event_loop(self._loop)
                self._lifespan_receive_queue = asyncio.Queue()
                self._async_adapter = AsyncServerGatewayInterface(
                    self.app,
                    raise_app_exceptions=self.raise_app_exceptions,
                    max_retries=self.max_retries,
                    lifespan_state=self._lifespan_state,
                )
                # Start lifespan handler
                self._lifespan_task = self._loop.create_task(self._handle_lifespan())
                self._started.set()
                self._loop.run_forever()

            self._thread = threading.Thread(target=run_loop, daemon=True)
            self._thread.start()
            self._started.wait()
            self._lifespan_startup_complete.wait()

            if self._lifespan_startup_failed is not None:
                raise self._lifespan_startup_failed

    async def _handle_lifespan(self) -> None:
        """Handle ASGI lifespan protocol."""
        scope = {
            "type": "lifespan",
            "asgi": {"version": "3.0"},
            "state": self._lifespan_state,
        }

        startup_complete = asyncio.Event()
        shutdown_complete = asyncio.Event()
        startup_failed: list[Exception] = []

        # Keep local reference to avoid race condition during shutdown
        receive_queue = self._lifespan_receive_queue

        async def receive() -> ASGIMessage:
            return await receive_queue.get()  # type: ignore[union-attr]

        async def send(message: ASGIMessage) -> None:
            if message["type"] == "lifespan.startup.complete":
                startup_complete.set()
            elif message["type"] == "lifespan.startup.failed":
                startup_failed.append(RuntimeError(message.get("message", "Lifespan startup failed")))
                startup_complete.set()
            elif message["type"] == "lifespan.shutdown.complete":
                shutdown_complete.set()
            elif message["type"] == "lifespan.shutdown.failed":
                shutdown_complete.set()

        async def run_lifespan() -> None:
            # Apps without lifespan support may return or raise. Only an explicit
            # lifespan.startup.failed message signals a startup failure.
            with contextlib.suppress(Exception):
                await self.app(scope, receive, send)
            startup_complete.set()

        lifespan_task = asyncio.create_task(run_lifespan())

        # Send startup event
        await receive_queue.put({"type": "lifespan.startup"})  # type: ignore[union-attr]
        await startup_complete.wait()

        if startup_failed:
            self._lifespan_startup_failed = startup_failed[0]
        self._lifespan_startup_complete.set()
        if lifespan_task.done():
            return

        # Wait for shutdown signal (loop.stop() will cancel this)
        try:
            await asyncio.Future()  # Wait forever until canceled
        except (asyncio.CancelledError, GeneratorExit):
            pass

        # Send shutdown event - must happen before loop stops
        if receive_queue is not None:
            try:
                await receive_queue.put({"type": "lifespan.shutdown"})
                await asyncio.wait_for(shutdown_complete.wait(), timeout=5.0)
            except (asyncio.TimeoutError, asyncio.CancelledError, RuntimeError):
                pass
        lifespan_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await lifespan_task

    def _do_send_ws(self, request: PreparedRequest, timeout: int | float | None) -> Response:
        """Handle WebSocket requests synchronously via the background loop."""
        from .._ws import ThreadASGIWebSocketExtension

        self._ensure_loop_running()

        future: Future[Response] = Future()

        async def run_ws() -> None:
            try:
                result = await self._async_adapter._do_send_ws(request, timeout)  # type: ignore[union-attr]
                _swap_context(result)

                # Wrap the async WS extension in a sync wrapper
                async_ext = result.raw.extension  # type: ignore[union-attr]
                result.raw.extension = ThreadASGIWebSocketExtension(async_ext, self._loop)  # type: ignore[union-attr]

                future.set_result(result)  # type: ignore[arg-type]
            except Exception as e:
                future.set_exception(e)

        self._loop.call_soon_threadsafe(lambda: self._loop.create_task(run_ws()))
        return future.result()

    def _do_send_sse(self, request: PreparedRequest, timeout: int | float | None = None) -> Response:
        """Handle SSE requests synchronously via the background loop."""
        from .._sse import ThreadASGISSEExtension

        self._ensure_loop_running()

        future: Future[Response] = Future()

        async def run_sse() -> None:
            try:
                result = await self._async_adapter._do_send_sse(request, timeout)  # type: ignore[union-attr]
                _swap_context(result)

                # Wrap the async SSE extension in a sync wrapper
                async_ext = result.raw.extension  # type: ignore[union-attr]
                result.raw.extension = ThreadASGISSEExtension(async_ext, self._loop)  # type: ignore[union-attr]

                future.set_result(result)  # type: ignore[arg-type]
            except Exception as e:
                future.set_exception(e)

        self._loop.call_soon_threadsafe(lambda: self._loop.create_task(run_sse()))
        return future.result()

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
        """Send a PreparedRequest to the ASGI application synchronously."""
        if isinstance(timeout, tuple):
            if len(timeout) == 3:
                timeout = timeout[2] or timeout[0]  # prefer total, fallback connect
            else:
                timeout = timeout[0]  # use connect
        elif isinstance(timeout, TimeoutSauce):
            timeout = timeout.total or timeout.connect_timeout

        from urllib.parse import urlparse

        parsed = urlparse(request.url)

        if parsed.scheme in ("ws", "wss"):
            return self._do_send_ws(request, timeout)

        if parsed.scheme in ("sse", "psse"):
            return self._do_send_sse(request, timeout)

        if stream:
            raise ValueError(
                "ThreadAsyncServerGatewayInterface does not support streaming responses. "
                "Use stream=False or migrate to pure async/await implementation."
            )

        self._ensure_loop_running()

        future: Future[Response] = Future()

        async def run_send() -> None:
            try:
                result = await self._async_adapter.send(  # type: ignore[union-attr]
                    request,
                    stream=False,
                    timeout=timeout,
                    verify=verify,
                    cert=cert,
                    proxies=proxies,
                )
                _swap_context(result)
                future.set_result(result)  # type: ignore[arg-type]
            except Exception as e:
                future.set_exception(e)

        self._loop.call_soon_threadsafe(lambda: self._loop.create_task(run_send()))

        return future.result()

    def close(self) -> None:
        """Clean up adapter resources."""
        if self._loop is not None and self._lifespan_task is not None:
            # Signal shutdown and wait for it to complete
            shutdown_done = threading.Event()

            async def do_shutdown() -> None:
                if self._lifespan_task is not None:
                    self._lifespan_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await self._lifespan_task
                shutdown_done.set()

            self._loop.call_soon_threadsafe(lambda: self._loop.create_task(do_shutdown()))
            shutdown_done.wait(timeout=6.0)

        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
        # Clear resources only after thread has stopped
        self._loop = None
        self._async_adapter = None
        self._lifespan_task = None
        self._lifespan_receive_queue = None
        self._started.clear()
        self._lifespan_startup_complete.clear()
        self._lifespan_startup_failed = None


__all__ = ("AsyncServerGatewayInterface", "ThreadAsyncServerGatewayInterface")
