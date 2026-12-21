from __future__ import annotations

import socket
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.client import parse_headers
from tempfile import TemporaryDirectory
from urllib.parse import quote

import pytest

from niquests import AsyncSession, RequestException, Session
from niquests.exceptions import InvalidSchema

pytestmark = pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="Unix sockets unavailable")
requires_docker = pytest.mark.skipif(sys.platform != "linux", reason="Requires the Docker socket on Linux")


@contextmanager
def unix_server(scheme, handler):
    def serve():
        conn, _ = listener.accept()
        with conn:
            conn.settimeout(5)
            handler(conn)

    # A long TMPDIR can exceed the Unix socket path limit on macOS.
    with TemporaryDirectory(dir="/tmp") as directory, socket.socket(socket.AF_UNIX) as listener:
        path = f"{directory}/niquests test.sock"
        listener.bind(path)
        listener.listen()
        listener.settimeout(5)
        with ThreadPoolExecutor(max_workers=1) as executor:
            peer = executor.submit(serve)
            yield f"{scheme}+unix://{quote(path, safe='')}"
            peer.result(timeout=5)


def http_echo(conn):
    with conn.makefile("rb") as stream:
        for _ in range(2):
            target = stream.readline().split()[1]
            parse_headers(stream)
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s" % (len(target), target))


def h2c_echo(conn):
    from jh2.config import H2Configuration
    from jh2.connection import H2Connection
    from jh2.events import RequestReceived

    h2 = H2Connection(config=H2Configuration(client_side=False))
    h2.initiate_connection()
    conn.sendall(h2.data_to_send())
    streams = []
    while len(streams) < 2:
        data = conn.recv(65535)
        assert data
        for event in h2.receive_data(data):
            if isinstance(event, RequestReceived):
                streams.append(event.stream_id)
                h2.send_headers(event.stream_id, [(b":status", b"200")])
                h2.send_data(event.stream_id, dict(event.headers)[b":path"], end_stream=True)
        conn.sendall(h2.data_to_send())
    assert streams == [1, 3]


@pytest.fixture(params=[11, 20], ids=["http1", "h2c"])
def unix_http(request):
    with unix_server("http", http_echo if request.param == 11 else h2c_echo) as url:
        yield url, request.param


@pytest.fixture(params=[False, True], ids=["complete", "early_close"])
def unix_sse(request):
    early_close = request.param

    def send_events(conn):
        with conn.makefile("rb") as stream:
            assert stream.readline() == b"GET /events HTTP/1.1\r\n"
            parse_headers(stream)
            conn.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nTransfer-Encoding: chunked\r\n\r\n"
                b"d\r\ndata: first\n\n\r\n"
            )
            if early_close:
                assert stream.read(1) == b""
            else:
                conn.sendall(b"e\r\ndata: second\n\n\r\n0\r\n\r\n")

    with unix_server("psse", send_events) as url:
        yield url + "/events", early_close


@pytest.fixture
def unix_websocket():
    pytest.importorskip("wsproto")
    from wsproto import ConnectionType, WSConnection, events

    def echo(conn):
        ws = WSConnection(ConnectionType.SERVER)
        while True:
            data = conn.recv(65535)
            assert data
            ws.receive_data(data)
            for event in ws.events():
                if isinstance(event, events.Request):
                    assert event.target == "/echo"
                    conn.sendall(ws.send(events.AcceptConnection()))
                elif isinstance(event, events.CloseConnection):
                    return
                elif isinstance(event, (events.TextMessage, events.BytesMessage)):
                    conn.sendall(ws.send(event))

    with unix_server("ws", echo) as url:
        yield url + "/echo"


class TestUnixSocketSync:
    """Synchronous Unix socket tests."""

    def test_connection_reuse(self, unix_http):
        url, version = unix_http
        with Session(timeout=5, disable_http1=version == 20) as session:
            session.trust_env = False
            for path in ("/first", "/second?q=1"):
                response = session.get(url + path)
                assert response.raw.version == version
                assert response.content == path.encode()

    def test_sse(self, unix_sse):
        url, early_close = unix_sse
        with Session(timeout=5) as session:
            session.trust_env = False
            with session.get(url, stream=True) as response:
                events = response.extension
                assert events.next_payload().data == "first"
                if not early_close:
                    assert events.next_payload().data == "second"
                    assert events.next_payload() is None
            assert events.closed

    def test_websocket(self, unix_websocket):
        with Session(timeout=5) as session:
            session.trust_env = False
            with session.get(unix_websocket) as response:
                assert response.status_code == 101
                ws = response.extension
                for message in ("hello", b"\x00\xff"):
                    ws.send_payload(message)
                    assert ws.next_payload() == message
                ws.close()
                assert ws.closed

    @pytest.mark.parametrize("scheme", ["sse+unix", "wss+unix"])
    def test_unsupported_scheme(self, scheme):
        with Session() as session:
            session.trust_env = False
            with pytest.raises(InvalidSchema):
                session.get(f"{scheme}://%2Ftmp%2Funused.sock/")

    def test_reject_proxy(self):
        with Session(timeout=5) as session:
            session.trust_env = False
            with pytest.raises(RequestException, match="unix socket cannot be associated with proxies"):
                session.get("http+unix://%2Ftmp%2Funused.sock/", proxies={"all": "http://127.0.0.1:1"})

    @requires_docker
    def test_docker_version_info(self):
        """Fetch Docker version info via Unix socket."""

        with Session() as session:
            response = session.get("http+unix://%2Fvar%2Frun%2Fdocker.sock/version")

            assert response.status_code == 200
            data = response.json()
            assert "Version" in data
            assert "ApiVersion" in data

    @requires_docker
    def test_docker_404_unknown_path(self):
        """Request unknown Docker API path returns 404."""

        with Session() as session:
            response = session.get("http+unix://%2Fvar%2Frun%2Fdocker.sock/nonexistent/path")

            assert response.status_code == 404


class TestUnixSocketAsync:
    """Asynchronous Unix socket tests."""

    @pytest.mark.asyncio
    async def test_connection_reuse(self, unix_http):
        url, version = unix_http
        async with AsyncSession(timeout=5, disable_http1=version == 20) as session:
            session.trust_env = False
            for path in ("/first", "/second?q=1"):
                response = await session.get(url + path)
                assert response.raw.version == version
                assert response.content == path.encode()

    @pytest.mark.asyncio
    async def test_sse(self, unix_sse):
        url, early_close = unix_sse
        async with AsyncSession(timeout=5) as session:
            session.trust_env = False
            async with await session.get(url, stream=True) as response:
                events = response.extension
                assert (await events.next_payload()).data == "first"
                if not early_close:
                    assert (await events.next_payload()).data == "second"
                    assert await events.next_payload() is None
            assert events.closed

    @pytest.mark.asyncio
    async def test_websocket(self, unix_websocket):
        async with AsyncSession(timeout=5) as session:
            session.trust_env = False
            async with await session.get(unix_websocket) as response:
                assert response.status_code == 101
                ws = response.extension
                for message in ("hello", b"\x00\xff"):
                    await ws.send_payload(message)
                    assert await ws.next_payload() == message
                await ws.close()
                assert ws.closed

    @pytest.mark.asyncio
    @pytest.mark.parametrize("scheme", ["sse+unix", "wss+unix"])
    async def test_unsupported_scheme(self, scheme):
        async with AsyncSession() as session:
            session.trust_env = False
            with pytest.raises(InvalidSchema):
                await session.get(f"{scheme}://%2Ftmp%2Funused.sock/")

    @pytest.mark.asyncio
    async def test_reject_proxy(self):
        async with AsyncSession(timeout=5) as session:
            session.trust_env = False
            with pytest.raises(RequestException, match="unix socket cannot be associated with proxies"):
                await session.get("http+unix://%2Ftmp%2Funused.sock/", proxies={"all": "http://127.0.0.1:1"})

    @requires_docker
    @pytest.mark.asyncio
    async def test_docker_version_info(self):
        """Fetch Docker version info via Unix socket asynchronously."""

        async with AsyncSession() as session:
            response = await session.get("http+unix://%2Fvar%2Frun%2Fdocker.sock/version")

            assert response.status_code == 200
            data = response.json()
            assert "Version" in data
            assert "ApiVersion" in data

    @requires_docker
    @pytest.mark.asyncio
    async def test_docker_404_unknown_path(self):
        """Request unknown Docker API path returns 404 asynchronously."""

        async with AsyncSession() as session:
            response = await session.get("http+unix://%2Fvar%2Frun%2Fdocker.sock/nonexistent/path")

            assert response.status_code == 404
