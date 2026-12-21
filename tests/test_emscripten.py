"""This module is horrific so far, I had to speed up the writing of this module to gain the
absolute minimal confidence that our WASM support isn't completely broken.
Each test is split into two functions to retrieve run_in_pyodide output(...) especially
the coverage aspect!
"""

from __future__ import annotations

import uuid

import pytest


@pytest.fixture(
    # Pickleable HTTP, WebSocket, and SSE origins passed into Pyodide.
    params=[
        pytest.param(
            ("http://localhost:8888", "ws://localhost:8888", "psse://localhost:8888"),
            id="local",
        ),
        pytest.param(
            ("https://httpbingo.org", "wss://httpbingo.org", "sse://httpbingo.org"),
            id="live",
        ),
    ]
)
def httpbin_target(request):
    request.getfixturevalue("requires_traefik_http" if request.param[0].startswith("http://") else "requires_wan")
    return request.param


@pytest.fixture
def pyodide_origin():
    """Serve exact event bytes and count requests across Fetch retries."""
    import gzip
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    attempts = {}
    release = threading.Event()
    resume = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_HEAD(self):
            self.send_response(200)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Expose-Headers", "*")
            self.send_header("Content-Length", "100")
            self.end_headers()

        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "*")
            self.end_headers()

        def do_GET(self):
            attempts[self.path] = attempts.get(self.path, 0) + 1
            if self.path == "/disconnect":
                return

            if self.path == "/handshake":
                release.wait(timeout=4)
                return
            if self.path == "/resume":
                resume.set()
                self.send_response(204)
                body = b""
            elif self.path == "/compressed":
                self.send_response(200)
                self.send_header("Content-Encoding", "gzip")
                body = gzip.compress(b"abc")
            elif self.path == "/missing":
                self.send_response(404)
                body = b"not found"
            elif self.path == "/release":
                release.set()
                self.send_response(204)
                body = b""
            elif self.path in ("/stall", "/short"):
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                body = b"x"
            elif self.path == "/events":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                body = (
                    b"\xef\xbb\xbfevent: update\r\nid: 42\r\nretry: 1500\r\ndata:  first\r\n\r\n"
                    b": keepalive\r\n\r\n"
                    b"ignored: field\r\nid: bad\x00id\r\nretry: invalid\r\ndata:second\r\n\r\n"
                    b"id:\ndata: a\ndata:\ndata: b\n\ndata: caf\xc3\xa9\r\r"
                )
            else:
                self.send_response(503)
                body = str(attempts[self.path]).encode()

            self.send_header("Access-Control-Allow-Origin", "*")
            if self.path != "/compressed":
                self.send_header("Access-Control-Expose-Headers", "*")
            # Leave one byte outstanding until the client has read the prefix.
            interrupted = self.path in ("/stall", "/events", "/short")
            self.send_header("Content-Length", str(len(body) + int(interrupted)))
            self.end_headers()
            if self.path == "/events":
                # Keep the second byte of é back until the first event has been read.
                self.wfile.write(body[:-3])
                resume.wait(timeout=5)
                body = body[-3:]
            self.wfile.write(body)
            if self.path in ("/stall", "/events"):
                release.wait(timeout=5)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        try:
            yield f"127.0.0.1:{server.server_port}"
        finally:
            resume.set()
            release.set()
            server.shutdown()
            thread.join()


# Handle the import safely. If pytest-pyodide is not installed (e.g. checks in IDE),
# we define a dummy decorator and mock fixtures to avoid NameError/fixture errors.
try:
    from pytest_pyodide import run_in_pyodide
except ImportError:

    def run_in_pyodide(*args, **kwargs):
        def decorator(func):
            return pytest.mark.skip(reason="pytest-pyodide not installed")(func)

        return decorator

    @pytest.fixture
    def selenium():
        pytest.skip("pytest-pyodide not installed")

    @pytest.fixture
    def selenium_jspi():
        pytest.skip("pytest-pyodide not installed")


@run_in_pyodide(packages=["micropip"])
async def _inner_test_sync_basic_get(selenium_jspi, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import Session

        with Session() as s:
            response = s.get(f"{httpbin_target[0]}/get")
            assert response.status_code == 200
            assert "headers" in response.json()
            assert "PyodideAdapter" in repr(s.get_adapter(response.url))
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_sync_basic_get(selenium_jspi, httpbin_target):
    """Test basic GET request works."""
    data = _inner_test_sync_basic_get(selenium_jspi, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_sync_basic_post(selenium_jspi, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import Session

        with Session() as s:
            response = s.post(f"{httpbin_target[0]}/post", json={"test": "data"})
            assert response.status_code == 200
            data = response.json()
            assert data["json"] == {"test": "data"}
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_sync_basic_post(selenium_jspi, httpbin_target):
    """Test basic POST request works."""
    data = _inner_test_sync_basic_post(selenium_jspi, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_sync_streaming_read(selenium_jspi, httpbin_target, origin):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage
    import pytest
    from js import Promise

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import Request, Session
        from niquests.exceptions import ConnectionError

        with Session() as s:
            response = s.get(f"{httpbin_target[0]}/stream/5", stream=True)
            assert response.status_code == 200

            chunks = []
            for chunk in response.iter_lines():
                if chunk:
                    chunks.append(chunk)

            assert len(chunks) == 5

            url = f"{httpbin_target[0]}/base64/aGVsbG8="
            response = s.send(Request("GET", url).prepare(), stream=True)
            assert b"".join(response.raw) == b"hello"
            assert response.raw.read() == b""

            response = s.get(url, stream=True)
            assert list(response.raw.stream(2)) == [b"he", b"ll", b"o"]
            response.close()
            assert response.raw.read() == b""

            empty = s.get(f"{httpbin_target[0]}/status/204", stream=True)
            assert empty.raw.read(1) == b""
            empty.close()

            response = s.get(f"http://{origin}/stall", stream=True)
            assert response.raw.read(1) == b"x"
            s.get(f"http://{origin}/release")
            await Promise.allSettled([response.raw._reader.closed])
            with pytest.raises(ConnectionError):
                response.raw.read()
            response.close()
            assert response.raw.read() == b""

            with pytest.raises(ConnectionError) as caught:
                s.get(f"http://{origin}/short")
            assert caught.value.response.status_code == 200
            assert not isinstance(caught.value.__cause__, AttributeError)

            # Content-Length can describe compressed bytes even when CORS hides the encoding.
            compressed = s.get(f"http://{origin}/compressed")
            assert compressed.content == b"abc"
            assert s.head(f"http://{origin}/resource").content == b""
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_sync_streaming_read(selenium_jspi, httpbin_target, pyodide_origin):
    """Test streaming response works."""
    data = _inner_test_sync_streaming_read(selenium_jspi, httpbin_target, pyodide_origin)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_sync_retry_works(selenium_jspi, httpbin_target, origin):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        import js
        import pytest
        from niquests.packages.urllib3.exceptions import MaxRetryError

        from niquests import RetryConfiguration, Session
        from niquests.exceptions import ConnectionError, ConnectTimeout

        with Session(retries=3) as s:
            response = s.get(f"{httpbin_target[0]}/get")
            assert response.status_code == 200

        retries = RetryConfiguration(total=1, status_forcelist=[503], raise_on_status=False)
        with Session(retries=retries) as s:
            response = s.get(f"http://{origin}/unavailable", timeout=(5, 5))
            assert response.status_code == 503
            assert response.content == b"2"

        with Session(retries=retries.new(raise_on_status=True)) as s:
            with pytest.raises(MaxRetryError, match="503"):
                s.get(f"http://{origin}/exhausted", timeout=(5, 5, 10))
            with pytest.raises(MaxRetryError, match="Failed to fetch"):
                s.get(f"http://{origin}/disconnect")

        with Session(retries=False) as s:
            with pytest.raises(ConnectionError, match="SSE connection"):
                s.get(f"psse://{origin}/disconnect")
            with pytest.raises(ConnectionError, match="WebSocket connection"):
                s.get(f"ws://{origin}/unavailable", timeout=1)

            if hasattr(js, "WebSocket"):
                with pytest.raises(ConnectTimeout):
                    s.get(f"ws://{origin}/handshake", timeout=0.5)
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_sync_retry_works(selenium_jspi, httpbin_target, pyodide_origin):
    """Test that retry mechanism works."""
    data = _inner_test_sync_retry_works(selenium_jspi, httpbin_target, pyodide_origin)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_async_basic_get(selenium, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import AsyncSession

        async with AsyncSession() as s:
            response = await s.get(f"{httpbin_target[0]}/get")
            assert response.status_code == 200
            assert "headers" in response.json()
            assert "AsyncPyodideAdapter" in repr(s.get_adapter(response.url))
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_async_basic_get(selenium, httpbin_target):
    """Test basic async GET request works."""
    data = _inner_test_async_basic_get(selenium, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_async_basic_post(selenium, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import AsyncSession

        async with AsyncSession() as s:
            response = await s.post(f"{httpbin_target[0]}/post", json={"test": "data"})
            assert response.status_code == 200
            data = response.json()
            assert data["json"] == {"test": "data"}
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_async_basic_post(selenium, httpbin_target):
    """Test basic async POST request works."""
    data = _inner_test_async_basic_post(selenium, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_async_streaming_read(selenium, httpbin_target, origin):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage
    import pytest
    from js import Promise

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import AsyncSession, Request
        from niquests.exceptions import ConnectionError

        async with AsyncSession() as s:
            response = await s.get(f"{httpbin_target[0]}/stream/5", stream=True)
            assert response.status_code == 200

            chunks = []
            async for chunk in response.iter_lines():
                if chunk:
                    chunks.append(chunk)

            assert len(chunks) == 5

            url = f"{httpbin_target[0]}/base64/aGVsbG8="
            assert (await s.send(Request("GET", url).prepare())).content == b"hello"
            response = await s.send(Request("GET", url).prepare(), stream=True)
            assert b"".join([chunk async for chunk in response.raw]) == b"hello"
            assert await response.raw.read() == b""

            response = await s.get(url, stream=True)
            assert [chunk async for chunk in response.raw.stream(2)] == [b"he", b"ll", b"o"]
            await response.close()
            assert await response.raw.read() == b""

            empty = await s.get(f"{httpbin_target[0]}/status/204", stream=True)
            assert await empty.raw.read(1) == b""
            await empty.close()

            empty = await s.get(f"{httpbin_target[0]}/status/204", stream=True)
            assert await empty.raw.read() == b""
            await empty.close()

            response = await s.get(f"http://{origin}/stall", stream=True)
            assert await response.raw.read(1) == b"x"
            await s.get(f"http://{origin}/release")
            await Promise.allSettled([response.raw._reader.closed])
            with pytest.raises(ConnectionError):
                await response.raw.read()
            await response.close()
            assert await response.raw.read() == b""

            with pytest.raises(ConnectionError) as caught:
                await s.get(f"http://{origin}/short")
            assert caught.value.response.status_code == 200
            assert not isinstance(caught.value.__cause__, AttributeError)

            # Content-Length can describe compressed bytes even when CORS hides the encoding.
            compressed = await s.get(f"http://{origin}/compressed")
            assert compressed.content == b"abc"
            assert (await s.head(f"http://{origin}/resource")).content == b""
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_async_streaming_read(selenium, httpbin_target, pyodide_origin):
    """Test async streaming response works."""
    data = _inner_test_async_streaming_read(selenium, httpbin_target, pyodide_origin)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_async_retry_works(selenium, httpbin_target, origin):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        import js
        import pytest
        from niquests.packages.urllib3.exceptions import MaxRetryError

        from niquests import AsyncSession, RetryConfiguration
        from niquests.exceptions import ConnectionError, ConnectTimeout

        async with AsyncSession(retries=3) as s:
            response = await s.get(f"{httpbin_target[0]}/get")
            assert response.status_code == 200

        retries = RetryConfiguration(total=1, status_forcelist=[503], raise_on_status=False)
        async with AsyncSession(retries=retries) as s:
            response = await s.get(f"http://{origin}/unavailable", timeout=(5, 5))
            assert response.status_code == 503
            assert response.content == b"2"

        async with AsyncSession(retries=retries.new(raise_on_status=True)) as s:
            with pytest.raises(MaxRetryError, match="503"):
                await s.get(f"http://{origin}/exhausted", timeout=(5, 5, 10))
            with pytest.raises(MaxRetryError, match="Failed to fetch"):
                await s.get(f"http://{origin}/disconnect")

        async with AsyncSession(retries=False) as s:
            with pytest.raises(ConnectionError, match="SSE connection"):
                await s.get(f"psse://{origin}/disconnect")
            with pytest.raises(ConnectionError, match="WebSocket connection"):
                await s.get(f"ws://{origin}/unavailable", timeout=1)

            if hasattr(js, "WebSocket"):
                with pytest.raises(ConnectTimeout):
                    await s.get(f"ws://{origin}/handshake", timeout=0.5)
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_async_retry_works(selenium, httpbin_target, pyodide_origin):
    """Test that async retry mechanism works."""
    data = _inner_test_async_retry_works(selenium, httpbin_target, pyodide_origin)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_sync_websocket(selenium_jspi, httpbin_target):
    import asyncio

    import micropip
    from pyodide.ffi import create_once_callable

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import sys

    if "emscripten" not in sys.platform:
        return b""

    try:
        from js import WebSocket  # noqa: F401
    except ImportError:
        import pytest

        pytest.skip("websocket support unavailable on platform")

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import Session

        with Session() as s:
            response = s.get(f"{httpbin_target[1]}/websocket/echo")
            assert response.status_code == 101

            ext = response.extension
            assert ext is not None
            assert ext.closed is False

            ext.send_payload("hello from niquests")
            msg = ext.next_payload()
            assert isinstance(msg, str)
            assert msg == "hello from niquests"

            # Wait for the browser to deliver the echo before asking for it.
            received = asyncio.Event()
            ext._ws.addEventListener("message", create_once_callable(lambda _: received.set()), once=True)
            ext.send_payload("queued")
            await asyncio.wait_for(received.wait(), timeout=5)
            assert ext.next_payload() == "queued"

            ext.close()
            assert ext.closed is True
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_sync_websocket(selenium_jspi, httpbin_target):
    """Test sync WebSocket via browser native API + JSPI."""
    data = _inner_test_sync_websocket(selenium_jspi, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_sync_websocket_binary(selenium_jspi, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    try:
        from js import WebSocket  # noqa: F401
    except ImportError:
        import pytest

        pytest.skip("websocket support unavailable on platform")

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import Request, Session

        with Session() as s:
            request = Request("GET", f"{httpbin_target[1]}/websocket/echo").prepare()
            response = s.send(request)
            assert response.status_code == 101

            ext = response.extension

            ext.send_payload(b"\x00\x01\x02\x03")
            msg = ext.next_payload()
            assert isinstance(msg, bytes)
            assert msg == b"\x00\x01\x02\x03"

            ext.close()
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_sync_websocket_binary(selenium_jspi, httpbin_target):
    """Test sync WebSocket binary message handling."""
    data = _inner_test_sync_websocket_binary(selenium_jspi, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_sync_websocket_close_from_server(selenium_jspi, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    try:
        from js import WebSocket  # noqa: F401
    except ImportError:
        import pytest

        pytest.skip("websocket support unavailable on platform")

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        import pytest

        from niquests import Session

        with Session() as s:
            response = s.get(f"{httpbin_target[1]}/websocket/echo?max_fragment_size=4&max_message_size=4")
            ext = response.extension
            assert ext.closed is False

            ext.send_payload("too long")
            assert ext.next_payload() is None
            assert ext.closed is True
            with pytest.raises(OSError, match="closed"):
                ext.send_payload("x")
            with pytest.raises(OSError, match="closed"):
                ext.next_payload()
            ext.close()
            assert not ext._proxies
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_sync_websocket_close_from_server(selenium_jspi, httpbin_target):
    """The server closes the socket when a frame exceeds its size limit."""
    data = _inner_test_sync_websocket_close_from_server(selenium_jspi, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_async_websocket(selenium, httpbin_target):
    import asyncio

    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    try:
        from js import WebSocket  # noqa: F401
    except ImportError:
        import pytest

        pytest.skip("websocket support unavailable on platform")

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        import pytest

        from niquests import AsyncSession

        async with AsyncSession() as s:
            response = await s.get(f"{httpbin_target[1]}/websocket/echo")
            assert response.status_code == 101

            ext = response.extension
            assert ext is not None
            assert ext.closed is False

            await ext.send_payload("hello from niquests async")
            msg = await ext.next_payload()
            assert isinstance(msg, str)
            assert msg == "hello from niquests async"

            pending = asyncio.create_task(ext.next_payload())
            await asyncio.sleep(0)
            await ext.close()
            assert await asyncio.wait_for(pending, timeout=5) is None
            assert ext.closed is True

            response = await s.get(f"{httpbin_target[1]}/websocket/echo?max_fragment_size=4&max_message_size=4")
            ext = response.extension
            await ext.send_payload("too long")
            assert await ext.next_payload() is None
            assert ext.closed is True
            with pytest.raises(OSError, match="closed"):
                await ext.send_payload("x")
            with pytest.raises(OSError, match="closed"):
                await ext.next_payload()
            await ext.close()
            assert not ext._proxies
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_async_websocket(selenium, httpbin_target):
    """Test async WebSocket via browser native API."""
    data = _inner_test_async_websocket(selenium, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_async_websocket_binary(selenium, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    try:
        from js import WebSocket  # noqa: F401
    except ImportError:
        import pytest

        pytest.skip("websocket support unavailable on platform")

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import AsyncSession

        async with AsyncSession() as s:
            response = await s.get(f"{httpbin_target[1]}/websocket/echo")
            assert response.status_code == 101

            ext = response.extension

            await ext.send_payload(b"\x00\x01\x02\x03")
            msg = await ext.next_payload()
            assert isinstance(msg, bytes)
            assert msg == b"\x00\x01\x02\x03"

            await ext.close()
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_async_websocket_binary(selenium, httpbin_target):
    """Test async WebSocket binary message handling."""
    data = _inner_test_async_websocket_binary(selenium, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_sync_sse(selenium_jspi, httpbin_target, origin):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage
    from js import Promise

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        import pytest
        from niquests.packages.urllib3.contrib.webextensions.sse import ServerSentEvent

        from niquests import Request, Session
        from niquests.exceptions import ConnectionError

        with Session() as s:
            response = s.get(f"{httpbin_target[2]}/sse?count=3&duration=1")
            assert response.status_code == 200

            ext = response.extension
            assert ext is not None
            assert ext.closed is False

            events = []
            while True:
                event = ext.next_payload()
                if event is None:
                    break
                assert isinstance(event, ServerSentEvent)
                events.append(event)

            assert len(events) >= 1
            assert ext.closed is True

            request = Request("GET", f"psse://{origin}/events").prepare()
            r = s.send(request)
            assert r.status_code == 200 and r.headers["Content-Type"] == "text/event-stream"
            ext = r.extension
            first = ext.next_payload()
            assert (first.event, first.data, first.id, first.retry) == ("update", " first", "42", 1500)
            second = ext.next_payload()
            assert (second.data, second.id, second.retry) == ("second", "42", None)
            s.get(f"http://{origin}/resume")
            third = ext.next_payload()
            assert (third.data, third.id) == ("a\n\nb", "")
            fourth = ext.next_payload()
            assert (fourth.data, fourth.id) == ("café", "")
            s.get(f"http://{origin}/release")
            await Promise.allSettled([ext._reader.closed])
            with pytest.raises(ConnectionError):
                ext.next_payload()
            ext.close()
            ext.close()
            assert ext.closed
            with pytest.raises(OSError, match="closed"):
                ext.next_payload()

            missing = s.get(f"psse://{origin}/missing")
            assert missing.status_code == 404 and missing.content == b"not found"
            assert missing.extension is None
            empty = s.get(f"psse://{origin}/release")
            assert empty.status_code == 204
            assert empty.extension.next_payload() is None
            unread = s.get(f"psse://{origin}/release").extension
            unread.close()
            assert unread.closed
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_sync_sse(selenium_jspi, httpbin_target, pyodide_origin):
    """Test sync SSE via pyfetch streaming + manual parsing."""
    data = _inner_test_sync_sse(selenium_jspi, httpbin_target, pyodide_origin)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_async_sse(selenium, httpbin_target, origin):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage
    from js import Promise

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        import pytest
        from niquests.packages.urllib3.contrib.webextensions.sse import ServerSentEvent

        from niquests import AsyncSession, Request
        from niquests.exceptions import ConnectionError

        async with AsyncSession() as s:
            response = await s.get(f"{httpbin_target[2]}/sse?count=3&duration=1")
            assert response.status_code == 200

            ext = response.extension
            assert ext is not None
            assert ext.closed is False

            events = []
            while True:
                event = await ext.next_payload()
                if event is None:
                    break
                assert isinstance(event, ServerSentEvent)
                events.append(event)

            assert len(events) >= 1
            assert ext.closed is True

            request = Request("GET", f"psse://{origin}/events").prepare()
            r = await s.send(request)
            assert r.status_code == 200 and r.headers["Content-Type"] == "text/event-stream"
            ext = r.extension
            first = await ext.next_payload()
            assert (first.event, first.data, first.id, first.retry) == ("update", " first", "42", 1500)
            second = await ext.next_payload()
            assert (second.data, second.id, second.retry) == ("second", "42", None)
            await s.get(f"http://{origin}/resume")
            third = await ext.next_payload()
            assert (third.data, third.id) == ("a\n\nb", "")
            fourth = await ext.next_payload()
            assert (fourth.data, fourth.id) == ("café", "")
            await s.get(f"http://{origin}/release")
            await Promise.allSettled([ext._reader.closed])
            with pytest.raises(ConnectionError):
                await ext.next_payload()
            await ext.close()
            await ext.close()
            assert ext.closed
            with pytest.raises(OSError, match="closed"):
                await ext.next_payload()

            missing = await s.get(f"psse://{origin}/missing")
            assert missing.status_code == 404 and missing.content == b"not found"
            assert missing.extension is None
            empty = await s.get(f"psse://{origin}/release")
            assert empty.status_code == 204
            assert await empty.extension.next_payload() is None
            unread = (await s.get(f"psse://{origin}/release")).extension
            await unread.close()
            assert unread.closed
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_async_sse(selenium, httpbin_target, pyodide_origin):
    """Test async SSE via pyfetch streaming + manual parsing."""
    data = _inner_test_async_sse(selenium, httpbin_target, pyodide_origin)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_sync_sse_send_raises(selenium_jspi, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        import pytest

        from niquests import Session

        with Session() as s:
            response = s.get(f"{httpbin_target[2]}/sse?count=1&duration=1")
            ext = response.extension

            with pytest.raises(NotImplementedError):
                ext.send_payload("test")

            ext.close()
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_sync_sse_send_raises(selenium_jspi, httpbin_target):
    """Test that SSE send_payload raises NotImplementedError."""
    data = _inner_test_sync_sse_send_raises(selenium_jspi, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_sync_timeout(selenium_jspi, httpbin_target, origin):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        import pytest
        from niquests.packages.urllib3.exceptions import MaxRetryError

        from niquests import Session, TimeoutConfiguration
        from niquests.exceptions import ConnectTimeout, ReadTimeout

        with Session() as s:
            with pytest.raises(ReadTimeout) as caught:
                s.get(f"http://{origin}/stall", timeout=0.5)
            assert caught.value.__cause__ is not None
            assert caught.value.response.status_code == 200
            response = s.get(f"http://{origin}/stall", timeout=0.5, stream=True)
            assert response.raw.read(1) == b"x"
            with pytest.raises(ReadTimeout):
                response.raw.read()
            response.close()

        with Session(retries=False) as s:
            with pytest.raises(ConnectTimeout):
                s.get(f"{httpbin_target[0]}/delay/5", timeout=0.5)

        with Session(retries=0) as s:
            with pytest.raises(MaxRetryError):
                s.get(f"{httpbin_target[0]}/delay/5", timeout=0.5)

        with Session(retries=0) as s:
            with pytest.raises(MaxRetryError):
                s.get(f"{httpbin_target[0]}/delay/5", timeout=TimeoutConfiguration(0.5))
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_sync_timeout(selenium_jspi, httpbin_target, pyodide_origin):
    """Test that timeout raises ConnectTimeout on slow responses."""
    data = _inner_test_sync_timeout(selenium_jspi, httpbin_target, pyodide_origin)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_async_timeout(selenium, httpbin_target, origin):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        import pytest
        from niquests.packages.urllib3.exceptions import MaxRetryError
        from pyodide.http import pyfetch

        from niquests import AsyncSession, TimeoutConfiguration
        from niquests.exceptions import ConnectTimeout, ReadTimeout
        from niquests.extensions.pyodide._async import _AsyncPyodideRawIO

        async with AsyncSession() as s:
            with pytest.raises(ReadTimeout) as caught:
                await s.get(f"http://{origin}/stall", timeout=0.5)
            assert caught.value.__cause__ is not None
            assert caught.value.response.status_code == 200
            response = await s.get(f"http://{origin}/stall", timeout=0.5, stream=True)
            assert await response.raw.read(1) == b"x"
            with pytest.raises(ReadTimeout):
                await response.raw.read()
            await response.close()

        async with AsyncSession(retries=False) as s:
            with pytest.raises(ConnectTimeout):
                await s.get(f"{httpbin_target[0]}/delay/5", timeout=0.5)

        async with AsyncSession(retries=0) as s:
            with pytest.raises(MaxRetryError):
                await s.get(f"{httpbin_target[0]}/delay/5", timeout=0.5)

        async with AsyncSession(retries=0) as s:
            with pytest.raises(MaxRetryError):
                await s.get(f"{httpbin_target[0]}/delay/5", timeout=TimeoutConfiguration(0.5))

        # Exercise the reader timeout independently of the Fetch abort signal.
        response = await pyfetch(f"http://{origin}/stall")
        raw = _AsyncPyodideRawIO(response.js_response, timeout=0.5)
        try:
            assert await raw.read(1) == b"x"
            with pytest.raises(ReadTimeout, match="streaming"):
                await raw.read(1)
        finally:
            await raw.close()
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_async_timeout(selenium, httpbin_target, pyodide_origin):
    """Test that async timeout raises ConnectTimeout on slow responses."""
    data = _inner_test_async_timeout(selenium, httpbin_target, pyodide_origin)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_sync_custom_request_headers(selenium_jspi, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import Session

        with Session() as s:
            response = s.get(
                f"{httpbin_target[0]}/headers",
                headers={"X-Custom-Test": "niquests-pyodide", "Accept": "application/json"},
            )
            assert response.status_code == 200

            data = response.json()
            # httpbingo returns the received headers
            headers = data.get("headers", {})
            assert "X-Custom-Test" in headers
            assert headers["X-Custom-Test"] == ["niquests-pyodide"]

            # Verify response headers are accessible
            assert "content-type" in response.headers
            assert "application/json" in response.headers["content-type"]
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_sync_custom_request_headers(selenium_jspi, httpbin_target):
    """Test that custom request headers are sent and response headers are parsed."""
    data = _inner_test_sync_custom_request_headers(selenium_jspi, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_async_custom_request_headers(selenium, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import AsyncSession

        async with AsyncSession() as s:
            response = await s.get(
                f"{httpbin_target[0]}/headers",
                headers={"X-Custom-Test": "niquests-pyodide", "Accept": "application/json"},
            )
            assert response.status_code == 200

            data = response.json()
            headers = data.get("headers", {})
            assert "X-Custom-Test" in headers
            assert headers["X-Custom-Test"] == ["niquests-pyodide"]

            assert "content-type" in response.headers
            assert "application/json" in response.headers["content-type"]
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_async_custom_request_headers(selenium, httpbin_target):
    """Test that async custom request headers are sent and response headers are parsed."""
    data = _inner_test_async_custom_request_headers(selenium, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_sync_forbidden_header_silently_dropped(selenium_jspi, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import Session

        with Session() as s:
            response = s.get(
                f"{httpbin_target[0]}/headers",
                headers={"Host": "evil.example.com", "Connection": "close", "X-Legit": "present"},
            )
            assert response.status_code == 200

            data = response.json()
            headers = data.get("headers", {})

            # The forbidden headers must NOT reach the server
            assert headers.get("Host", [None])[0] != "evil.example.com"
            assert headers.get("Connection", [""])[0] != "close"

            # Non-forbidden headers must still be sent
            assert "X-Legit" in headers
            assert headers["X-Legit"] == ["present"]
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_sync_forbidden_header_silently_dropped(selenium_jspi, httpbin_target):
    """Test that forbidden headers (e.g. Host) are silently stripped and do not cause errors."""
    data = _inner_test_sync_forbidden_header_silently_dropped(selenium_jspi, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_async_forbidden_header_silently_dropped(selenium, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import AsyncSession

        async with AsyncSession() as s:
            response = await s.get(
                f"{httpbin_target[0]}/headers",
                headers={"Host": "evil.example.com", "Connection": "close", "X-Legit": "present"},
            )
            assert response.status_code == 200

            data = response.json()
            headers = data.get("headers", {})

            # The forbidden headers must NOT reach the server
            assert headers.get("Host", [None])[0] != "evil.example.com"
            assert headers.get("Connection", [""])[0] != "close"

            # Non-forbidden headers must still be sent
            assert "X-Legit" in headers
            assert headers["X-Legit"] == ["present"]
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_async_forbidden_header_silently_dropped(selenium, httpbin_target):
    """Test that forbidden headers (e.g. Host) are silently stripped and do not cause errors (async)."""
    data = _inner_test_async_forbidden_header_silently_dropped(selenium, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_sync_non_ok_response(selenium_jspi, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        import pytest

        from niquests import Session
        from niquests.exceptions import HTTPError

        with Session() as s:
            response = s.get(f"{httpbin_target[0]}/status/418")
            assert response.status_code == 418
            assert response.ok is False

            with pytest.raises(HTTPError, match="418"):
                response.raise_for_status()
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_sync_non_ok_response(selenium_jspi, httpbin_target):
    """Test non-OK responses and raise_for_status."""
    data = _inner_test_sync_non_ok_response(selenium_jspi, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_async_non_ok_response(selenium, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        import pytest

        from niquests import AsyncSession
        from niquests.exceptions import HTTPError

        async with AsyncSession() as s:
            response = await s.get(f"{httpbin_target[0]}/status/418")
            assert response.status_code == 418
            assert response.ok is False

            with pytest.raises(HTTPError, match="418"):
                response.raise_for_status()
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_async_non_ok_response(selenium, httpbin_target):
    """Test async non-OK responses and raise_for_status."""
    data = _inner_test_async_non_ok_response(selenium, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_sync_binary_response(selenium_jspi, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import Session

        with Session() as s:
            response = s.get(f"{httpbin_target[0]}/image/jpeg")
            assert response.status_code == 200
            assert "image/jpeg" in response.headers.get("content-type", "")

            # JPEG files start with FF D8
            assert isinstance(response.content, bytes)
            assert len(response.content) > 100
            assert response.content[:2] == b"\xff\xd8"
            assert response.raw.read(2) == response.content[:2]
            assert response.raw.read() == response.content[2:]
            assert response.raw.read() == b""
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_sync_binary_response(selenium_jspi, httpbin_target):
    """Test binary response content (JPEG image)."""
    data = _inner_test_sync_binary_response(selenium_jspi, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_async_binary_response(selenium, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import AsyncSession

        async with AsyncSession() as s:
            response = await s.get(f"{httpbin_target[0]}/image/jpeg")
            assert response.status_code == 200
            assert "image/jpeg" in response.headers.get("content-type", "")

            assert isinstance(response.content, bytes)
            assert len(response.content) > 100
            assert response.content[:2] == b"\xff\xd8"
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_async_binary_response(selenium, httpbin_target):
    """Test async binary response content (JPEG image)."""
    data = _inner_test_async_binary_response(selenium, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_sync_redirect(selenium_jspi, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import Session

        with Session() as s:
            response = s.get(f"{httpbin_target[0]}/redirect/3")
            assert response.status_code == 200
            # After 3 redirects, we should end up at /get
            assert response.url.endswith("/get") or "/get" in response.url
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_sync_redirect(selenium_jspi, httpbin_target):
    """Test that redirects are followed and final URL is correct."""
    data = _inner_test_sync_redirect(selenium_jspi, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_async_redirect(selenium, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import AsyncSession

        async with AsyncSession() as s:
            response = await s.get(f"{httpbin_target[0]}/redirect/3")
            assert response.status_code == 200
            assert response.url.endswith("/get") or "/get" in response.url
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_async_redirect(selenium, httpbin_target):
    """Test that async redirects are followed and final URL is correct."""
    data = _inner_test_async_redirect(selenium, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_sync_string_body(selenium_jspi, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import Session

        with Session() as s:
            response = s.post(
                f"{httpbin_target[0]}/post",
                data="raw string body",
                headers={"Content-Type": "text/plain"},
            )
            assert response.status_code == 200
            data = response.json()
            assert data.get("data") == "raw string body"
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_sync_string_body(selenium_jspi, httpbin_target):
    """Test POST with a raw string body."""
    data = _inner_test_sync_string_body(selenium_jspi, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_async_string_body(selenium, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import AsyncSession

        async with AsyncSession() as s:
            response = await s.post(
                f"{httpbin_target[0]}/post",
                data="raw string body",
                headers={"Content-Type": "text/plain"},
            )
            assert response.status_code == 200
            data = response.json()
            assert data.get("data") == "raw string body"
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_async_string_body(selenium, httpbin_target):
    """Test async POST with a raw string body."""
    data = _inner_test_async_string_body(selenium, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_sync_iterable_body(selenium_jspi, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import Session

        def body_gen():
            yield b"chunk1"
            yield bytearray(b"chunk2")
            yield memoryview(b"c-h-u-n-k-3")[::2]

        with Session() as s:
            response = s.post(
                f"{httpbin_target[0]}/post",
                data=body_gen(),
                headers={"Content-Type": "application/octet-stream"},
            )
            assert response.status_code == 200
            data = response.json()
            assert "Y2h1bmsxY2h1bmsyY2h1bmsz" in data.get("data", "")

            response = s.post(
                f"{httpbin_target[0]}/post",
                data=memoryview(b"a-b-c")[::2],
                headers={"Content-Type": "application/octet-stream"},
            )
            assert "YWJj" in response.json()["data"]
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_sync_iterable_body(selenium_jspi, httpbin_target):
    """Test POST with a generator/iterable body."""
    data = _inner_test_sync_iterable_body(selenium_jspi, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_async_iterable_body(selenium, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import AsyncSession

        def body_gen():
            yield b"chunk1"
            yield bytearray(b"chunk2")
            yield memoryview(b"c-h-u-n-k-3")[::2]

        async with AsyncSession() as s:
            response = await s.post(
                f"{httpbin_target[0]}/post",
                data=body_gen(),
                headers={"Content-Type": "application/octet-stream"},
            )
            assert response.status_code == 200
            data = response.json()
            assert "Y2h1bmsxY2h1bmsyY2h1bmsz" in data.get("data", "")

            response = await s.post(
                f"{httpbin_target[0]}/post",
                data=memoryview(b"a-b-c")[::2],
                headers={"Content-Type": "application/octet-stream"},
            )
            assert "YWJj" in response.json()["data"]
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_async_iterable_body(selenium, httpbin_target):
    """Test async POST with a generator/iterable body."""
    data = _inner_test_async_iterable_body(selenium, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_sync_iterable_str_body(selenium_jspi, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import Session

        def str_body_gen():
            yield "hello "
            yield "world"

        with Session() as s:
            response = s.post(
                f"{httpbin_target[0]}/post",
                data=str_body_gen(),
                headers={"Content-Type": "text/plain"},
            )
            assert response.status_code == 200
            data = response.json()
            assert data.get("data") == "hello world"
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_sync_iterable_str_body(selenium_jspi, httpbin_target):
    """Test POST with a generator yielding str chunks."""
    data = _inner_test_sync_iterable_str_body(selenium_jspi, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_async_iterable_str_body(selenium, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import AsyncSession

        def str_body_gen():
            yield "hello "
            yield "world"

        async with AsyncSession() as s:
            response = await s.post(
                f"{httpbin_target[0]}/post",
                data=str_body_gen(),
                headers={"Content-Type": "text/plain"},
            )
            assert response.status_code == 200
            data = response.json()
            assert data.get("data") == "hello world"
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_async_iterable_str_body(selenium, httpbin_target):
    """Test async POST with a generator yielding str chunks."""
    data = _inner_test_async_iterable_str_body(selenium, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_async_async_iterable_body(selenium, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import AsyncSession

        async def body_gen():
            yield b"chunk1"
            yield bytearray(b"chunk2")
            yield memoryview(b"c-h-u-n-k-3")[::2]

        async with AsyncSession() as s:
            response = await s.post(
                f"{httpbin_target[0]}/post",
                data=body_gen(),
                headers={"Content-Type": "application/octet-stream"},
            )
            assert response.status_code == 200
            data = response.json()
            assert "Y2h1bmsxY2h1bmsyY2h1bmsz" in data.get("data", "")
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_async_async_iterable_body(selenium, httpbin_target):
    """Test async POST with an async generator body (covers __aiter__ path)."""
    data = _inner_test_async_async_iterable_body(selenium, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_async_async_iterable_str_body(selenium, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import AsyncSession

        async def str_body_gen():
            yield "hello "
            yield "world"

        async with AsyncSession() as s:
            response = await s.post(
                f"{httpbin_target[0]}/post",
                data=str_body_gen(),
                headers={"Content-Type": "text/plain"},
            )
            assert response.status_code == 200
            data = response.json()
            assert data.get("data") == "hello world"
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_async_async_iterable_str_body(selenium, httpbin_target):
    """Test async POST with an async generator yielding str chunks."""
    data = _inner_test_async_async_iterable_str_body(selenium, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_sync_sse_raw_mode(selenium_jspi, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import Session

        with Session() as s:
            response = s.get(f"{httpbin_target[2]}/sse?count=2&duration=1")
            assert response.status_code == 200

            ext = response.extension
            assert ext is not None

            events = []
            while True:
                event = ext.next_payload(raw=True)
                if event is None:
                    break
                assert isinstance(event, str)
                assert event.endswith("\n\n")
                events.append(event)

            assert len(events) >= 1
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_sync_sse_raw_mode(selenium_jspi, httpbin_target):
    """Test sync SSE with raw=True returns raw event strings."""
    data = _inner_test_sync_sse_raw_mode(selenium_jspi, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_async_sse_raw_mode(selenium, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import AsyncSession

        async with AsyncSession() as s:
            response = await s.get(f"{httpbin_target[2]}/sse?count=2&duration=1")
            assert response.status_code == 200

            ext = response.extension
            assert ext is not None

            events = []
            while True:
                event = await ext.next_payload(raw=True)
                if event is None:
                    break
                assert isinstance(event, str)
                assert event.endswith("\n\n")
                events.append(event)

            assert len(events) >= 1
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_async_sse_raw_mode(selenium, httpbin_target):
    """Test async SSE with raw=True returns raw event strings."""
    data = _inner_test_async_sse_raw_mode(selenium, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_sync_sse_via_stream(selenium_jspi, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import Session

        with Session() as s:
            response = s.get(
                f"{httpbin_target[0]}/sse?count=3&duration=1",
                stream=True,
            )
            assert response.status_code == 200

            chunks = []
            for chunk in response.iter_content(chunk_size=1024):
                if chunk:
                    chunks.append(chunk)

            assert len(chunks) >= 1
            raw = b"".join(chunks)
            # SSE events contain "data:" fields
            assert b"data:" in raw
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_sync_sse_via_stream(selenium_jspi, httpbin_target):
    """Test consuming an SSE endpoint as a plain stream (no sse:// scheme)."""
    data = _inner_test_sync_sse_via_stream(selenium_jspi, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_async_sse_via_stream(selenium, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        from niquests import AsyncSession

        async with AsyncSession() as s:
            response = await s.get(
                f"{httpbin_target[0]}/sse?count=3&duration=1",
                stream=True,
            )
            assert response.status_code == 200

            chunks = []
            async for chunk in await response.iter_content(chunk_size=1024):
                if chunk:
                    chunks.append(chunk)

            assert len(chunks) >= 1
            raw = b"".join(chunks)
            # SSE events contain "data:" fields
            assert b"data:" in raw
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_async_sse_via_stream(selenium, httpbin_target):
    """Test consuming an SSE endpoint as a plain async stream (no sse:// scheme)."""
    data = _inner_test_async_sse_via_stream(selenium, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)


@run_in_pyodide(packages=["micropip"])
async def _inner_test_async_concurrent_gather(selenium, httpbin_target):
    import micropip

    await micropip.install(["./niquests-0.0.dev0-py3-none-any.whl", "coverage"], deps=True)

    import coverage

    cov = coverage.Coverage(source=["niquests"])
    cov.start()
    try:
        import asyncio

        from niquests import AsyncSession

        async with AsyncSession() as s:

            async def do_get(req_id):
                resp = await s.get(f"{httpbin_target[0]}/get?req={req_id}")
                return req_id, resp

            results = await asyncio.gather(
                do_get("a1"),
                do_get("b2"),
                do_get("c3"),
                do_get("d4"),
                do_get("e5"),
            )

            assert len(results) == 5

            seen_ids = set()
            for req_id, resp in results:
                assert resp.status_code == 200
                data = resp.json()
                assert data["args"]["req"] == [req_id]
                seen_ids.add(req_id)

            assert seen_ids == {"a1", "b2", "c3", "d4", "e5"}
    finally:
        cov.stop()
        cov.save()
    with open(".coverage", "rb") as f:
        return f.read()


def test_async_concurrent_gather(selenium, httpbin_target):
    """Test that 5 concurrent async requests via asyncio.gather all complete."""
    data = _inner_test_async_concurrent_gather(selenium, httpbin_target)
    if data:
        with open(f".coverage.pyodide.{uuid.uuid4().hex}", "wb") as f:
            f.write(data)
