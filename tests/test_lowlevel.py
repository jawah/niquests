from __future__ import annotations

import gzip
import hashlib
import io
import pickle
import sys
import threading
from contextlib import nullcontext, suppress
from http.client import parse_headers
from json import JSONDecodeError
from urllib.request import parse_http_list, parse_keqv_list

import aiofiles
import pytest
from aiofiles.tempfile import NamedTemporaryFile
from jh2.exceptions import StreamClosedError
from niquests.packages.urllib3.exceptions import InsecureRequestWarning, InvalidHeader, SecurityWarning
from packaging.version import Version

import niquests
from tests.testserver.server import Server, consume_socket_content

from .utils import override_environ

_urllib3_before_2_25_912 = Version(niquests.packages.urllib3.__version__) < Version("2.25.912")


def echo_response_handler(sock):
    """Simple handler that will take request and echo it back to requester."""
    request_content = consume_socket_content(sock, timeout=0.5)

    text_200 = (b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s") % (
        len(request_content),
        request_content,
    )
    sock.send(text_200)


def test_chunked_upload():
    """can safely send generators"""
    close_server = threading.Event()
    server = Server.basic_response_server(wait_to_close_event=close_server)
    data = iter([b"a", b"b", b"c"])
    pulse = []

    def track(req):
        progress = req.upload_progress
        pulse.append((progress.percentage, repr(progress)))

    with server as (host, port):
        url = f"http://{host}:{port}/"
        r = niquests.post(url, data=data, stream=True, hooks={"on_upload": [track]})
        close_server.set()  # release server block

    assert r.status_code == 200
    assert r.request.headers["Transfer-Encoding"] == "chunked"
    assert all(percentage is None for percentage, _ in pulse)
    assert "in progress" in pulse[0][1]
    assert pulse[-1][1] == "<Progress 3 bytes sent (completed)>"


@pytest.fixture(params=(b"payload", b"a" * 65537), ids=("short", "compressible"))
def gzip_upload(tmp_path, request):
    path = tmp_path / "upload.gz"
    path.write_bytes(gzip.compress(request.param))
    with gzip.open(path, "rb") as fp:
        yield fp, request.param


def assert_chunked_upload(server, expected):
    headers, body = server.handler_results[0].split(b"\r\n\r\n", 1)
    assert b"transfer-encoding: chunked" in headers.lower()
    assert b"content-length:" not in headers.lower()
    stream = io.BytesIO(body)
    received = bytearray()
    while True:
        size = int(stream.readline(), 16)
        if not size:
            break
        received.extend(stream.read(size))
        assert stream.readline() == b"\r\n"
    assert stream.read() == b"\r\n"
    assert received == expected


def test_chunked_upload_with_absolute_seek_only():
    class AbsoluteSeekStream(io.BytesIO):
        def seek(self, offset):
            return super().seek(offset)

    data = AbsoluteSeekStream(b"skip-payload")
    data.seek(5)
    server = Server.basic_response_server(request_timeout=0.1)
    with server as (host, port):
        r = niquests.post(f"http://{host}:{port}/", data=data)
    assert r.status_code == 200
    assert_chunked_upload(server, b"payload")


def test_chunked_gzip_upload(gzip_upload):
    fp, expected = gzip_upload
    server = Server.basic_response_server(request_timeout=0.1)
    with server as (host, port):
        r = niquests.post(f"http://{host}:{port}/", data=fp)
    assert r.status_code == 200
    assert_chunked_upload(server, expected)


@pytest.mark.asyncio
@pytest.mark.parametrize("async_file", (False, True))
async def test_async_chunked_gzip_upload(gzip_upload, async_file):
    fp, expected = gzip_upload
    server = Server.basic_response_server(request_timeout=0.1)
    with server as (host, port):
        r = await niquests.apost(f"http://{host}:{port}/", data=aiofiles.threadpool.wrap(fp) if async_file else fp)
    assert r.status_code == 200
    assert_chunked_upload(server, expected)


def test_chunked_encoding_error():
    """get a ChunkedEncodingError if the server returns a bad response"""

    def incomplete_chunked_response_handler(sock):
        request_content = consume_socket_content(sock, timeout=0.5)

        # The server never ends the request and doesn't provide any valid chunks
        sock.send(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n")

        return request_content

    close_server = threading.Event()
    server = Server(incomplete_chunked_response_handler)

    with server as (host, port):
        url = f"http://{host}:{port}/"
        with pytest.raises(niquests.exceptions.ChunkedEncodingError):
            niquests.get(url)
        close_server.set()  # release server block


@pytest.mark.xfail(
    _urllib3_before_2_25_912,
    strict=True,
    raises=InvalidHeader,
    reason="urllib3-future treats an invalid chunk size as an HTTP header",
)
class TestInvalidChunkSize:
    @pytest.fixture
    def url(self):
        server = Server.text_response_server(
            "HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\nxx\r\n", request_timeout=0.1
        )
        with server as (host, port):
            yield f"http://{host}:{port}/"

    def test_sync(self, url):
        with niquests.get(url, stream=True, timeout=5) as r:
            chunks = r.iter_content(3)
            assert next(chunks) == b"abc"
            with pytest.raises(niquests.exceptions.ChunkedEncodingError):
                next(chunks)

    @pytest.mark.asyncio
    async def test_async(self, url):
        async with niquests.AsyncSession(timeout=5) as s:
            async with await s.get(url, stream=True) as r:
                chunks = await r.iter_content(3)
                assert await chunks.__anext__() == b"abc"
                with pytest.raises(niquests.exceptions.ChunkedEncodingError):
                    await chunks.__anext__()


@pytest.mark.asyncio
@pytest.mark.parametrize("client", ["sync", "async"])
@pytest.mark.parametrize("raw", [True, False])
async def test_download_progress_with_redacted_length(httpbin, client, raw):
    def redact_length(response, **kwargs):
        # The transport has already parsed the length before the hook runs.
        response.headers["Content-Length"] = "redacted"

    url = httpbin("base64/YWJjZGVmZ2g=")
    if client == "sync":
        with niquests.get(url, stream=True, hooks={"response": redact_length}) as r:
            body = b"".join(r.iter_raw(4) if raw else r.iter_content(4))
    else:
        async with niquests.AsyncSession() as s:
            async with await s.get(url, stream=True, hooks={"response": redact_length}) as r:
                chunks = await r.iter_raw(4) if raw else await r.iter_content(4)
                body = b"".join([chunk async for chunk in chunks])

    assert body == b"abcdefgh"
    assert r.download_progress.total == len(body)
    assert r.download_progress.content_length is None
    assert r.download_progress.percentage is None
    assert r.download_progress.is_completed
    assert not r.download_progress.any_error


@pytest.fixture(params=["disconnect", "timeout"])
def interrupted_download(request):
    release = threading.Event()
    stall = request.param == "timeout"

    def handler(sock):
        consume_socket_content(sock, timeout=0.1)
        sock.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 8\r\n\r\ndata")
        if stall:
            release.wait(5)

    with Server(handler) as (host, port):
        try:
            error = niquests.exceptions.ConnectionError if stall else niquests.exceptions.ChunkedEncodingError
            yield f"http://{host}:{port}", error
        finally:
            release.set()


@pytest.mark.parametrize("raw", (True, False))
def test_interrupted_download(interrupted_download, raw):
    url, error = interrupted_download
    with niquests.get(url, stream=True, timeout=(5, 1)) as r:
        chunks = r.iter_raw(4) if raw else r.iter_content(4)
        assert next(chunks) == b"data"
        assert not r.download_progress.is_completed
        with pytest.raises(error):
            next(chunks)
        assert r.download_progress.percentage == 50
        assert r.download_progress.any_error
        assert not r.download_progress.is_completed


@pytest.mark.asyncio
@pytest.mark.parametrize("raw", (True, False))
async def test_async_interrupted_download(interrupted_download, raw):
    url, error = interrupted_download
    async with niquests.AsyncSession() as s:
        async with await s.get(url, stream=True, timeout=(5, 1)) as r:
            chunks = await r.iter_raw(4) if raw else await r.iter_content(4)
            assert await chunks.__anext__() == b"data"
            assert not r.download_progress.is_completed
            with pytest.raises(error):
                await chunks.__anext__()
            assert r.download_progress.percentage == 50
            assert r.download_progress.any_error
            assert not r.download_progress.is_completed


def test_interrupted_content(interrupted_download):
    url, error = interrupted_download
    with niquests.get(url, stream=True, timeout=(5, 1)) as r:
        with pytest.raises(error):
            r.content


@pytest.mark.asyncio
async def test_async_interrupted_content(interrupted_download):
    url, error = interrupted_download
    async with niquests.AsyncSession() as s:
        async with await s.get(url, stream=True, timeout=(5, 1)) as r:
            with pytest.raises(error):
                await r.content


@pytest.fixture
def invalid_tls_body():
    import socket
    import ssl

    import trustme

    ca = trustme.CA()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ca.issue_cert("127.0.0.1").configure_cert(context)
    release = threading.Event()

    def handler(sock):
        sock.settimeout(5)
        with context.wrap_socket(sock, server_side=True) as conn:
            with conn.makefile("rb") as request:
                request.readline()
                parse_headers(request)
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 20\r\n\r\n")
            # Corrupt the TLS record only after the client has received the headers.
            if release.wait(5):
                with socket.socket(fileno=conn.detach()) as raw:
                    raw.sendall(b"invalid TLS body")

    with Server(handler, host="127.0.0.1") as (host, port):
        try:
            yield f"https://{host}:{port}/", ca.cert_pem.bytes(), release
        finally:
            release.set()


def test_invalid_tls_body(invalid_tls_body):
    url, ca, release = invalid_tls_body
    with niquests.get(url, verify=ca, stream=True, timeout=(3, None)) as r:
        assert r.status_code == 200
        release.set()
        with pytest.raises(niquests.exceptions.SSLError):
            r.content


@pytest.mark.asyncio
async def test_async_invalid_tls_body(invalid_tls_body):
    url, ca, release = invalid_tls_body
    async with niquests.AsyncSession() as s:
        async with await s.get(url, verify=ca, stream=True, timeout=(3, None)) as r:
            assert r.status_code == 200
            release.set()
            with pytest.raises(niquests.exceptions.SSLError):
                await r.content


def test_chunked_upload_uses_only_specified_host_header():
    """Ensure we use only the specified Host header for chunked niquests."""
    close_server = threading.Event()
    server = Server(echo_response_handler, wait_to_close_event=close_server)

    data = iter([b"a", b"b", b"c"])
    custom_host = "sample-host"

    with server as (host, port):
        url = f"http://{host}:{port}/"
        r = niquests.post(url, data=data, headers={"Host": custom_host}, stream=True)
        close_server.set()  # release server block

    expected_header = b"Host: %s\r\n" % custom_host.encode("utf-8")
    assert expected_header in r.content
    assert r.content.count(b"Host: ") == 1


def test_chunked_upload_doesnt_skip_host_header():
    """Ensure we don't omit all Host headers with chunked niquests."""
    close_server = threading.Event()
    server = Server(echo_response_handler, wait_to_close_event=close_server)

    data = iter([b"a", b"b", b"c"])

    with server as (host, port):
        expected_host = f"{host}:{port}"
        url = f"http://{host}:{port}/"
        r = niquests.post(url, data=data, stream=True)
        close_server.set()  # release server block

    expected_header = b"Host: %s\r\n" % expected_host.encode("utf-8")
    assert expected_header in r.content
    assert r.content.count(b"Host: ") == 1


def test_conflicting_content_lengths():
    """Ensure we correctly throw an InvalidHeader error if multiple
    conflicting Content-Length headers are returned.
    """

    def multiple_content_length_response_handler(sock):
        request_content = consume_socket_content(sock, timeout=0.5)
        response = (
            b"HTTP/1.1 200 OK\r\n"
            b"Content-Type: text/plain\r\n"
            b"Content-Length: 16\r\n"
            b"Content-Length: 32\r\n\r\n"
            b"-- Bad Actor -- Original Content\r\n"
        )
        sock.send(response)

        return request_content

    close_server = threading.Event()
    server = Server(multiple_content_length_response_handler)

    with server as (host, port):
        url = f"http://{host}:{port}/"
        with pytest.raises(niquests.exceptions.InvalidHeader):
            niquests.get(url)
        close_server.set()


@pytest.fixture(params=("SHA", "MD5-sess", "SHA-256", "SHA-256-sess"))
def digest_upload(request):
    algorithm = request.param
    challenge = f'Digest realm="test", nonce="abc", algorithm={algorithm}'
    if algorithm == "MD5-sess":
        challenge += ', qop="auth-int, auth"'
    elif algorithm.startswith("SHA-256"):
        challenge += ', qop="unknown, auth-int"'

    def handler(sock):
        sock.settimeout(5)
        with sock.makefile("rb") as stream:
            line = stream.readline()
            headers = parse_headers(stream)
            body = stream.read(int(headers.get("Content-Length", 0)))
        status = "200 OK" if "Authorization" in headers else f"401 Unauthorized\r\nWWW-Authenticate: {challenge}"
        sock.sendall(f"HTTP/1.1 {status}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
        return line, headers, body

    body = io.BytesIO(b"skip-body")
    body.seek(5)
    return Server(handler, requests_to_handle=2), body, algorithm


def assert_digest_upload(response, server, algorithm):
    assert response.status_code == 200
    assert [r.status_code for r in response.history] == [401]
    (line, headers, body), (retry_line, retry_headers, retry_body) = server.handler_results
    assert line == retry_line == b"PUT /upload?part=2 HTTP/1.1\r\n"
    assert body == retry_body == b"body"
    assert "Authorization" not in headers
    scheme, value = retry_headers["Authorization"].split(" ", 1)
    assert scheme == "Digest"
    fields = parse_keqv_list(parse_http_list(value))
    assert fields["username"] == "user"
    assert fields["realm"] == "test"
    assert fields["nonce"] == "abc"
    assert fields["uri"] == "/upload?part=2"
    assert fields["algorithm"] == algorithm
    if algorithm == "SHA":
        assert "qop" not in fields
        # Without qop the response is fixed for this nonce, method and URI.
        assert fields["response"] == "8408f77bdb83ee2d467df5d585d6ef51a3998ae3"
    elif algorithm == "MD5-sess":
        assert fields["qop"] == "auth"
        assert fields["nc"] == "00000001"
        cnonce = fields["cnonce"]
        credentials = hashlib.md5(b"user:test:pass").hexdigest()
        ha1 = hashlib.md5(f"{credentials}:abc:{cnonce}".encode()).hexdigest()
        ha2 = hashlib.md5(b"PUT:/upload?part=2").hexdigest()
        expected = hashlib.md5(f"{ha1}:abc:00000001:{cnonce}:auth:{ha2}".encode()).hexdigest()
        assert fields["response"] == expected
    else:
        assert fields["qop"] == "auth-int"
        assert fields["nc"] == "00000001"
        ha1 = hashlib.sha256(b"user:test:pass").hexdigest()
        if algorithm == "SHA-256-sess":
            ha1 = hashlib.sha256(f"{ha1}:abc:{fields['cnonce']}".encode()).hexdigest()
        entity = hashlib.sha256(retry_body).hexdigest()
        ha2 = hashlib.sha256(f"PUT:/upload?part=2:{entity}".encode()).hexdigest()
        expected = f"{ha1}:abc:00000001:{fields['cnonce']}:auth-int:{ha2}"
        assert fields["response"] == hashlib.sha256(expected.encode()).hexdigest()


def test_digest_auth_rewinds_upload(digest_upload):
    server, body, algorithm = digest_upload
    with server as (host, port):
        auth = niquests.auth.HTTPDigestAuth("user", "pass")
        r = niquests.put(f"http://{host}:{port}/upload?part=2", data=body, auth=auth)
    assert_digest_upload(r, server, algorithm)


@pytest.mark.asyncio
async def test_async_digest_auth_rewinds_upload(digest_upload):
    server, body, algorithm = digest_upload
    with server as (host, port):
        auth = niquests.auth.AsyncHTTPDigestAuth("user", "pass")
        r = await niquests.aput(f"http://{host}:{port}/upload?part=2", data=body, auth=auth)
    assert_digest_upload(r, server, algorithm)


@pytest.mark.asyncio
async def test_async_digest_auth_rewinds_async_file(digest_upload):
    server, _, algorithm = digest_upload
    async with NamedTemporaryFile() as body:
        await body.write(b"body")
        await body.seek(0)
        with server as (host, port):
            auth = niquests.auth.AsyncHTTPDigestAuth("user", "pass")
            r = await niquests.aput(f"http://{host}:{port}/upload?part=2", data=body, auth=auth)
    assert_digest_upload(r, server, algorithm)


@pytest.fixture(
    params=[
        "404 Not Found",
        '401 Unauthorized\r\nWWW-Authenticate: Basic realm="test"',
        '401 Unauthorized\r\nWWW-Authenticate: Digest realm="test", nonce="abc", qop="unknown"',
    ],
    ids=["not-found", "basic", "unknown"],
)
def digest_no_retry(request):
    response = f"HTTP/1.1 {request.param}\r\nContent-Length: 6\r\nConnection: close\r\n\r\ndenied"
    with Server.text_response_server(response, request_timeout=0.1) as (host, port):
        yield f"http://{host}:{port}/upload", int(request.param[:3])


def test_digest_auth_leaves_upload_at_end_without_retry(digest_no_retry):
    url, status = digest_no_retry
    body = io.BytesIO(b"payload")
    auth = niquests.auth.HTTPDigestAuth("user", "pass")
    with niquests.put(url, data=body, auth=auth, stream=True) as r:
        assert r.status_code == status
        assert not r.history
        assert r.content == b"denied"
        assert body.tell() == len(b"payload")


@pytest.mark.asyncio
async def test_async_digest_auth_leaves_upload_at_end_without_retry(digest_no_retry):
    url, status = digest_no_retry
    body = io.BytesIO(b"payload")
    auth = niquests.auth.AsyncHTTPDigestAuth("user", "pass")
    async with await niquests.aput(url, data=body, auth=auth, stream=True) as r:
        assert r.status_code == status
        assert not r.history
        assert await r.content == b"denied"
        assert body.tell() == len(b"payload")


def test_digest_auth_discards_unsupported_challenge(httpbin):
    with niquests.Session(auth=niquests.auth.HTTPDigestAuth("user", "pass")) as s:
        assert s.get(httpbin("digest-auth", "auth", "user", "pass")).status_code == 200
        # Reject the cached credentials and offer an unknown qop.
        challenge = 'WWW-Authenticate: Digest realm="test", nonce="abc", qop="unknown"'
        response = f"HTTP/1.1 401 Unauthorized\r\n{challenge}\r\nContent-Length: 0\r\n\r\n"
        with Server.text_response_server(response, request_timeout=0.1) as (host, port):
            r = s.get(f"http://{host}:{port}/")
        assert r.status_code == 401
        assert not r.history
        assert "Authorization" not in s.get(httpbin("headers")).json()["headers"]


def test_digest_auth_unknown_algorithm():
    response = (
        "HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\n"
        'WWW-Authenticate: Digest realm="test", nonce="abc", algorithm=UNKNOWN\r\n\r\n'
    )
    with Server.text_response_server(response, request_timeout=0.1) as (host, port):
        with pytest.raises(ValueError, match="UNKNOWN.*not supported"):
            niquests.get(f"http://{host}:{port}/", auth=niquests.auth.HTTPDigestAuth("user", "pass"))


@pytest.mark.parametrize("algorithm", ["MD5", "MD5-sess", "SHA-512-256"])
def test_digest_auth_hash_availability(algorithm):
    response = (
        "HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\nConnection: close\r\n"
        f'WWW-Authenticate: Digest realm="test", nonce="abc", algorithm={algorithm}, qop="auth-int"\r\n\r\n'
    )
    try:
        if algorithm == "SHA-512-256":
            hashlib.new("sha512_256")
        else:
            hashlib.md5()
    except (AttributeError, ValueError):
        requests = 1
        expected = pytest.raises(ValueError, match=f"{algorithm.upper()}.*unavailable")
    else:
        requests = 2
        expected = nullcontext()

    with Server.text_response_server(response, requests_to_handle=requests, request_timeout=0.1) as (host, port):
        with expected:
            r = niquests.get(f"http://{host}:{port}/", auth=niquests.auth.HTTPDigestAuth("user", "pass"))
            assert len(r.history) == 1
            assert "qop=auth-int" in r.request.headers["Authorization"]


@pytest.mark.xfail(
    sys.version_info
    < (
        3,
        8,
    ),
    reason="Bug with socket unexpected close server side",
)
def test_digestauth_401_count_reset_on_redirect():
    """Ensure we correctly reset num_401_calls after a successful digest auth,
    followed by a 302 redirect to another digest auth prompt.

    See https://github.com/psf/requests/issues/1979.
    """
    text_401 = (
        b"HTTP/1.1 401 UNAUTHORIZED\r\n"
        b"Content-Length: 0\r\n"
        b'WWW-Authenticate: Digest nonce="6bf5d6e4da1ce66918800195d6b9130d"'
        b', opaque="372825293d1c26955496c80ed6426e9e", '
        b'realm="me@kennethreitz.com", qop=auth\r\n\r\n'
    )

    text_302 = b"HTTP/1.1 302 FOUND\r\nContent-Length: 0\r\nLocation: /\r\n\r\n"

    text_200 = b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n"

    expected_digest = (
        b'Authorization: Digest username="user", realm="me@kennethreitz.com", nonce="6bf5d6e4da1ce66918800195d6b9130d", uri="/"'
    )

    auth = niquests.auth.HTTPDigestAuth("user", "pass")

    def digest_response_handler(sock):
        # Respond to initial GET with a challenge.
        request_content = consume_socket_content(sock, timeout=0.5)
        assert request_content.startswith(b"GET / HTTP/1.1")
        sock.send(text_401)

        # Verify we receive an Authorization header in response, then redirect.
        request_content = consume_socket_content(sock, timeout=0.5)
        assert expected_digest in request_content
        sock.send(text_302)

        # Verify Authorization isn't sent to the redirected host,
        # then send another challenge.
        request_content = consume_socket_content(sock, timeout=0.5)
        assert b"Authorization:" not in request_content
        sock.send(text_401)

        # Verify Authorization is sent correctly again, and return 200 OK.
        request_content = consume_socket_content(sock, timeout=0.5)
        assert expected_digest in request_content
        sock.send(text_200)

        return request_content

    close_server = threading.Event()
    server = Server(digest_response_handler, wait_to_close_event=close_server)

    with server as (host, port):
        url = f"http://{host}:{port}/"
        r = niquests.get(url, auth=auth)
        # Verify server succeeded in authenticating.
        assert r.status_code == 200
        # Verify Authorization was sent in final request.
        assert "Authorization" in r.request.headers
        assert r.request.headers["Authorization"].startswith("Digest ")
        # Verify redirect happened as we expected.
        assert r.history[0].status_code == 302
        close_server.set()


def test_digestauth_cross_host_redirect_does_not_answer_challenge():
    """Ensure HTTPDigestAuth does not answer a 401 Digest challenge after a
    cross-host redirect and strips digest hooks on cross-origin redirects.
    """
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    second_server_headers: list[dict[str, str]] = []

    class TargetHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            second_server_headers.append({k.lower(): v for k, v in self.headers.items()})
            if "authorization" in second_server_headers[-1]:
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()
            else:
                self.send_response(401)
                self.send_header(
                    "WWW-Authenticate",
                    'Digest nonce="attacker-nonce", realm="attacker", qop=auth',
                )
                self.send_header("Content-Length", "0")
                self.end_headers()

        def log_message(self, format, *args):
            pass

    target_server = ThreadingHTTPServer(("127.0.0.1", 0), TargetHandler)
    target_port = target_server.server_address[1]
    target_thread = threading.Thread(target=target_server.serve_forever, daemon=True)
    target_thread.start()

    class OriginHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{target_port}/trap")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format, *args):
            pass

    origin_server = ThreadingHTTPServer(("127.0.0.1", 0), OriginHandler)
    origin_port = origin_server.server_address[1]
    origin_thread = threading.Thread(target=origin_server.serve_forever, daemon=True)
    origin_thread.start()

    try:
        auth = niquests.auth.HTTPDigestAuth("victim", "secret")
        r = niquests.get(f"http://127.0.0.1:{origin_port}/start", auth=auth)
    finally:
        origin_server.shutdown()
        origin_server.server_close()
        target_server.shutdown()
        target_server.server_close()

    assert r.status_code == 401
    assert len(r.history) == 1
    assert r.history[0].status_code == 302
    assert len(second_server_headers) == 1
    assert "authorization" not in second_server_headers[0]
    assert "Authorization" not in r.request.headers


def test_digestauth_cross_port_redirect_does_not_answer_challenge():
    """Ensure HTTPDigestAuth does not answer a 401 Digest challenge after a
    same-host, cross-port redirect.
    """
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    second_server_headers: list[dict[str, str]] = []

    class TargetHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            second_server_headers.append({k.lower(): v for k, v in self.headers.items()})
            if "authorization" in second_server_headers[-1]:
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()
            else:
                self.send_response(401)
                self.send_header(
                    "WWW-Authenticate",
                    'Digest nonce="attacker-nonce", realm="attacker", qop=auth',
                )
                self.send_header("Content-Length", "0")
                self.end_headers()

        def log_message(self, format, *args):
            pass

    target_server = ThreadingHTTPServer(("127.0.0.1", 0), TargetHandler)
    target_port = target_server.server_address[1]
    target_thread = threading.Thread(target=target_server.serve_forever, daemon=True)
    target_thread.start()

    class OriginHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{target_port}/trap")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format, *args):
            pass

    origin_server = ThreadingHTTPServer(("127.0.0.1", 0), OriginHandler)
    origin_port = origin_server.server_address[1]
    origin_thread = threading.Thread(target=origin_server.serve_forever, daemon=True)
    origin_thread.start()

    try:
        auth = niquests.auth.HTTPDigestAuth("victim", "secret")
        r = niquests.get(f"http://127.0.0.1:{origin_port}/start", auth=auth)
    finally:
        origin_server.shutdown()
        origin_server.server_close()
        target_server.shutdown()
        target_server.server_close()

    assert r.status_code == 401
    assert len(r.history) == 1
    assert len(second_server_headers) == 1
    assert "authorization" not in second_server_headers[0]


@pytest.mark.asyncio
async def test_async_digestauth_cross_host_redirect_does_not_answer_challenge():
    """Ensure AsyncHTTPDigestAuth does not answer a 401 Digest challenge after
    a cross-host redirect.
    """
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    second_server_headers: list[dict[str, str]] = []

    class TargetHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            second_server_headers.append({k.lower(): v for k, v in self.headers.items()})
            if "authorization" in second_server_headers[-1]:
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()
            else:
                self.send_response(401)
                self.send_header(
                    "WWW-Authenticate",
                    'Digest nonce="attacker-nonce", realm="attacker", qop=auth',
                )
                self.send_header("Content-Length", "0")
                self.end_headers()

        def log_message(self, format, *args):
            pass

    target_server = ThreadingHTTPServer(("127.0.0.1", 0), TargetHandler)
    target_port = target_server.server_address[1]
    target_thread = threading.Thread(target=target_server.serve_forever, daemon=True)
    target_thread.start()

    class OriginHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{target_port}/trap")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format, *args):
            pass

    origin_server = ThreadingHTTPServer(("127.0.0.1", 0), OriginHandler)
    origin_port = origin_server.server_address[1]
    origin_thread = threading.Thread(target=origin_server.serve_forever, daemon=True)
    origin_thread.start()

    try:
        auth = niquests.auth.AsyncHTTPDigestAuth("victim", "secret")
        async with niquests.AsyncSession() as session:
            r = await session.get(f"http://127.0.0.1:{origin_port}/start", auth=auth)
    finally:
        origin_server.shutdown()
        origin_server.server_close()
        target_server.shutdown()
        target_server.server_close()

    assert r.status_code == 401
    assert len(r.history) == 1
    assert len(second_server_headers) == 1
    assert "authorization" not in second_server_headers[0]


def test_digestauth_handle_401_ignores_cross_origin_response():
    """Defense in depth: handle_401 ignores 401 challenges from another origin."""
    auth = niquests.auth.HTTPDigestAuth("victim", "secret")
    origin_req = niquests.Request("GET", "https://trusted.example/start").prepare()
    auth(origin_req)

    other_req = niquests.Request("GET", "https://evil.example/trap").prepare()
    resp = niquests.Response()
    resp.status_code = 401
    resp.request = other_req
    resp.headers["WWW-Authenticate"] = 'Digest nonce="attacker-nonce", realm="attacker", qop=auth'

    result = auth.handle_401(resp)
    assert result is resp
    assert "Authorization" not in other_req.headers


@pytest.mark.xfail(
    sys.version_info
    < (
        3,
        8,
    ),
    reason="Bug with socket unexpected close server side",
)
def test_digestauth_401_only_sent_once():
    """Ensure we correctly respond to a 401 challenge once, and then
    stop responding if challenged again.
    """
    text_401 = (
        b"HTTP/1.1 401 UNAUTHORIZED\r\n"
        b"Content-Length: 0\r\n"
        b'WWW-Authenticate: Digest nonce="6bf5d6e4da1ce66918800195d6b9130d"'
        b', opaque="372825293d1c26955496c80ed6426e9e", '
        b'realm="me@kennethreitz.com", qop=auth\r\n\r\n'
    )

    expected_digest = (
        b'Authorization: Digest username="user", realm="me@kennethreitz.com", nonce="6bf5d6e4da1ce66918800195d6b9130d", uri="/"'
    )

    auth = niquests.auth.HTTPDigestAuth("user", "pass")

    def digest_failed_response_handler(sock):
        # Respond to initial GET with a challenge.
        request_content = consume_socket_content(sock, timeout=0.5)
        assert request_content.startswith(b"GET / HTTP/1.1")
        sock.send(text_401)

        # Verify we receive an Authorization header in response, then
        # challenge again.
        request_content = consume_socket_content(sock, timeout=0.5)
        assert expected_digest in request_content
        sock.send(text_401)

        # Verify the client didn't respond to second challenge.
        request_content = consume_socket_content(sock, timeout=0.5)
        assert request_content == b""

        return request_content

    close_server = threading.Event()
    server = Server(digest_failed_response_handler, wait_to_close_event=close_server)

    with server as (host, port):
        url = f"http://{host}:{port}/"
        r = niquests.get(url, auth=auth)
        # Verify server didn't authenticate us.
        assert r.status_code == 401
        assert r.history[0].status_code == 401
        close_server.set()


@pytest.mark.skipif(sys.platform == "win32" and sys.version_info < (3, 8), reason="Skipped on Windows with Python 3.7")
@pytest.mark.asyncio
async def test_async_digestauth_401_basic():
    """Test that AsyncHTTPDigestAuth works with AsyncSession.

    This test verifies that digest authentication properly handles 401 challenges
    in async context by using the AsyncHTTPDigestAuth class which awaits the
    coroutine returned by connection.send().
    """
    text_401 = (
        b"HTTP/1.1 401 UNAUTHORIZED\r\n"
        b"Content-Length: 0\r\n"
        b'WWW-Authenticate: Digest nonce="6bf5d6e4da1ce66918800195d6b9130d"'
        b', opaque="372825293d1c26955496c80ed6426e9e", '
        b'realm="me@kennethreitz.com", qop=auth\r\n\r\n'
    )

    text_200 = b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n"

    expected_digest = (
        b'Authorization: Digest username="user", realm="me@kennethreitz.com", nonce="6bf5d6e4da1ce66918800195d6b9130d", uri="/"'
    )

    auth = niquests.auth.AsyncHTTPDigestAuth("user", "pass")

    def digest_response_handler(sock):
        # Respond to initial GET with a challenge.
        request_content = consume_socket_content(sock, timeout=0.5)
        assert request_content.startswith(b"GET / HTTP/1.1")
        sock.send(text_401)

        # Verify we receive an Authorization header in response.
        request_content = consume_socket_content(sock, timeout=0.5)
        assert expected_digest in request_content
        sock.send(text_200)

        return request_content

    close_server = threading.Event()
    server = Server(digest_response_handler, wait_to_close_event=close_server)

    with server as (host, port):
        url = f"http://{host}:{port}/"
        async with niquests.AsyncSession() as session:
            r = await session.get(url, auth=auth)
        # Verify server succeeded in authenticating.
        assert r.status_code == 200
        # Verify Authorization was sent in final request.
        assert "Authorization" in r.request.headers
        assert r.request.headers["Authorization"].startswith("Digest ")
        close_server.set()


@pytest.mark.skipif(sys.platform == "win32" and sys.version_info < (3, 8), reason="Skipped on Windows with Python 3.7")
def test_sync_digestauth_works_with_sync_session():
    """Test that HTTPDigestAuth (sync) still works with regular Session.

    This is a regression test to ensure the sync auth class still works
    correctly in sync contexts after adding async support.
    """
    text_401 = (
        b"HTTP/1.1 401 UNAUTHORIZED\r\n"
        b"Content-Length: 0\r\n"
        b'WWW-Authenticate: Digest nonce="6bf5d6e4da1ce66918800195d6b9130d"'
        b', opaque="372825293d1c26955496c80ed6426e9e", '
        b'realm="me@kennethreitz.com", qop=auth\r\n\r\n'
    )

    text_200 = b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n"

    expected_digest = b'Authorization: Digest username="user", realm="me@kennethreitz.com"'

    auth = niquests.auth.HTTPDigestAuth("user", "pass")

    def digest_response_handler(sock):
        # First request without auth
        request_content = consume_socket_content(sock, timeout=0.5)
        assert request_content.startswith(b"GET / HTTP/1.1")
        sock.send(text_401)

        # Second request with auth
        request_content = consume_socket_content(sock, timeout=0.5)
        assert expected_digest in request_content
        sock.send(text_200)

    close_server = threading.Event()
    server = Server(digest_response_handler, wait_to_close_event=close_server)

    with server as (host, port):
        url = f"http://{host}:{port}/"
        with niquests.Session() as session:
            r = session.get(url, auth=auth)
        assert r.status_code == 200
        assert "Authorization" in r.request.headers
        assert r.request.headers["Authorization"].startswith("Digest ")
        close_server.set()


def test_digestauth_only_on_4xx():
    """Ensure we only send digestauth on 4xx challenges.

    See https://github.com/psf/requests/issues/3772.
    """
    text_200_chal = (
        b"HTTP/1.1 200 OK\r\n"
        b"Content-Length: 0\r\n"
        b'WWW-Authenticate: Digest nonce="6bf5d6e4da1ce66918800195d6b9130d"'
        b', opaque="372825293d1c26955496c80ed6426e9e", '
        b'realm="me@kennethreitz.com", qop=auth\r\n\r\n'
    )

    auth = niquests.auth.HTTPDigestAuth("user", "pass")

    def digest_response_handler(sock):
        # Respond to GET with a 200 containing www-authenticate header.
        request_content = consume_socket_content(sock, timeout=0.5)
        assert request_content.startswith(b"GET / HTTP/1.1")
        sock.send(text_200_chal)

        # Verify the client didn't respond with auth.
        request_content = consume_socket_content(sock, timeout=0.5)
        assert request_content == b""

        return request_content

    close_server = threading.Event()
    server = Server(digest_response_handler, wait_to_close_event=close_server)

    with server as (host, port):
        url = f"http://{host}:{port}/"
        r = niquests.get(url, auth=auth)
        # Verify server didn't receive auth from us.
        assert r.status_code == 200
        assert len(r.history) == 0
        close_server.set()


_schemes_by_var_prefix = [
    ("http", ["http"]),
    ("https", ["https"]),
    ("all", ["http", "https"]),
]

_proxy_combos = []
for prefix, schemes in _schemes_by_var_prefix:
    for scheme in schemes:
        _proxy_combos.append((f"{prefix}_proxy", scheme))

_proxy_combos += [(var.upper(), scheme) for var, scheme in _proxy_combos]


@pytest.mark.parametrize("var,scheme", _proxy_combos)
def test_use_proxy_from_environment(httpbin, var, scheme):
    url = f"{scheme}://httpbingo.org"
    fake_proxy = Server()  # do nothing with the requests; just close the socket
    with fake_proxy as (host, port):
        proxy_url = f"socks5://{host}:{port}"
        kwargs = {var: proxy_url}
        with override_environ(**kwargs):
            # fake proxy's lack of response will cause a ConnectionError
            with pytest.raises(niquests.exceptions.ConnectionError):
                niquests.get(url)

        # the fake proxy received a request
        assert len(fake_proxy.handler_results) == 1

        # it had actual content (not checking for SOCKS protocol for now)
        assert len(fake_proxy.handler_results[0]) > 0


@pytest.mark.asyncio
async def test_async_socks5_proxy_auth():
    def read_field(stream):
        return stream.read(stream.read(1)[0])

    def handle(sock):
        sock.settimeout(5)
        with sock.makefile("rb") as stream:
            version, methods = stream.read(1), read_field(stream)
            sock.sendall(b"\x05\x02")  # Select username/password authentication.
            auth = stream.read(1), read_field(stream), read_field(stream)
            sock.sendall(b"\x01\x00")
            connect = stream.read(4), read_field(stream), int.from_bytes(stream.read(2), "big")
            sock.sendall(b"\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x50")
            request, headers = stream.readline(), parse_headers(stream)
            sock.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
            return version, methods, auth, connect, request, headers

    proxy = Server(handle)
    with proxy as (host, port):
        async with niquests.AsyncSession(timeout=5) as session:
            session.trust_env = False
            proxies = {"http": f"socks5h://user:p%40ss@{host}:{port}"}
            response = await session.get("http://example.test/resource", proxies=proxies)

    assert response.content == b"ok"
    version, methods, auth, connect, request, headers = proxy.handler_results[0]
    assert version == b"\x05" and 2 in methods
    assert auth == (b"\x01", b"user", b"p@ss")
    assert connect == (b"\x05\x01\x00\x03", b"example.test", 80)
    assert request == b"GET /resource HTTP/1.1\r\n"
    assert "Proxy-Authorization" not in headers
    assert "Authorization" not in headers


@pytest.mark.xfail(
    sys.version_info
    < (
        3,
        8,
    ),
    reason="Bug with socket unexpected close server side",
)
def test_redirect_rfc1808_to_non_ascii_location():
    path = "š"
    expected_path = b"%C5%A1"
    redirect_request = []  # stores the second request to the server

    def redirect_resp_handler(sock):
        consume_socket_content(sock, timeout=0.5)
        location = f"//{host}:{port}/{path}"
        sock.send((b"HTTP/1.1 301 Moved Permanently\r\nContent-Length: 0\r\nLocation: %s\r\n\r\n") % location.encode("utf8"))
        redirect_request.append(consume_socket_content(sock, timeout=0.5))
        sock.send(b"HTTP/1.1 200 OK\r\n\r\n")

    close_server = threading.Event()
    server = Server(redirect_resp_handler, wait_to_close_event=close_server)

    with server as (host, port):
        url = f"http://{host}:{port}"
        r = niquests.get(url=url, allow_redirects=True)
        assert r.status_code == 200
        assert len(r.history) == 1
        assert r.history[0].status_code == 301
        assert redirect_request[0].startswith(b"GET /" + expected_path + b" HTTP/1.1")
        assert r.url == "{}/{}".format(url, expected_path.decode("ascii"))

        close_server.set()


def test_fragment_not_sent_with_request():
    """Verify that the fragment portion of a URI isn't sent to the server."""
    close_server = threading.Event()
    server = Server(echo_response_handler, wait_to_close_event=close_server)

    with server as (host, port):
        url = f"http://{host}:{port}/path/to/thing/#view=edit&token=hunter2"
        r = niquests.get(url)
        raw_request = r.content

        assert r.status_code == 200
        headers, body = raw_request.split(b"\r\n\r\n", 1)
        status_line, headers = headers.split(b"\r\n", 1)

        assert status_line == b"GET /path/to/thing/ HTTP/1.1"
        for frag in (b"view", b"edit", b"token", b"hunter2"):
            assert frag not in headers
            assert frag not in body

        close_server.set()


@pytest.mark.xfail(
    sys.version_info
    < (
        3,
        8,
    ),
    reason="Bug with socket unexpected close server side",
)
def test_fragment_update_on_redirect():
    """Verify we only append previous fragment if one doesn't exist on new
    location. If a new fragment is encountered in a Location header, it should
    be added to all subsequent niquests.
    """

    def response_handler(sock):
        consume_socket_content(sock, timeout=0.5)
        sock.send(b"HTTP/1.1 302 FOUND\r\nContent-Length: 0\r\nLocation: /get#relevant-section\r\n\r\n")
        consume_socket_content(sock, timeout=0.5)
        sock.send(b"HTTP/1.1 302 FOUND\r\nContent-Length: 0\r\nLocation: /final-url/\r\n\r\n")
        consume_socket_content(sock, timeout=0.5)
        sock.send(b"HTTP/1.1 200 OK\r\n\r\n")

    close_server = threading.Event()
    server = Server(response_handler, wait_to_close_event=close_server)

    with server as (host, port):
        url = f"http://{host}:{port}/path/to/thing/#view=edit&token=hunter2"
        r = niquests.get(url)

        assert r.status_code == 200
        assert len(r.history) == 2
        assert r.history[0].request.url == url

        # Verify we haven't overwritten the location with our previous fragment.
        assert r.history[1].request.url == f"http://{host}:{port}/get#relevant-section"
        # Verify previous fragment is used and not the original.
        assert r.url == f"http://{host}:{port}/final-url/#relevant-section"

        close_server.set()


def json_response_server(body, content_type="application/octet-stream"):
    def response_handler(sock):
        consume_socket_content(sock, timeout=0.1)
        headers = f"HTTP/1.1 200 OK\r\nContent-Type: {content_type}\r\nContent-Length: {len(body)}\r\n\r\n"
        sock.sendall(headers.encode("ascii") + body)

    return Server(response_handler)


@pytest.mark.parametrize("encoding", ("utf-16", "utf-32"))
def test_json_alt_utf_encodings(encoding):
    with json_response_server('{"か":"カ"}'.encode(encoding)) as (host, port):
        r = niquests.get(f"http://{host}:{port}/")
        assert r.json() == {"か": "カ"}
        assert r.text == '{"か":"カ"}'


@pytest.mark.asyncio
@pytest.mark.parametrize("encoding", ("utf-16", "utf-32"))
async def test_async_json_alt_utf_encodings(encoding):
    with json_response_server('{"か":"カ"}'.encode(encoding)) as (host, port):
        async with niquests.AsyncSession() as s:
            async with await s.get(f"http://{host}:{port}/", stream=True) as r:
                assert await r.json() == {"か": "カ"}
                assert await r.text == '{"か":"カ"}'


@pytest.fixture(
    params=[
        ("application/json", b"", ""),
        ("application/json", b'{"value":}', '{"value":}'),
        ("application/octet-stream", '{"か"="カ"}'.encode("utf-16"), '{"か"="カ"}'),
        ("application/octet-stream; charset=base64", b"AAEC", None),
        ("application/octet-stream", bytes(range(256)), None),
    ],
    ids=["empty", "malformed", "utf-16", "non-text", "binary"],
)
def invalid_json_response(request):
    content_type, body, text = request.param
    with json_response_server(body, content_type) as (host, port):
        yield f"http://{host}:{port}/", text


def test_json_decode_compatibility(invalid_json_response):
    url, text = invalid_json_response
    r = niquests.get(url)
    with pytest.raises(niquests.exceptions.JSONDecodeError) as excinfo:
        r.json()
    assert isinstance(excinfo.value, niquests.exceptions.RequestException)
    assert isinstance(excinfo.value, JSONDecodeError)
    assert r.text == text
    assert excinfo.value.doc == (text or "")
    if text:
        assert text not in str(excinfo.value)


@pytest.mark.asyncio
async def test_async_json_decode_compatibility(invalid_json_response):
    url, text = invalid_json_response
    async with niquests.AsyncSession() as s:
        async with await s.get(url, stream=True) as r:
            with pytest.raises(niquests.exceptions.JSONDecodeError) as excinfo:
                await r.json()
            assert isinstance(excinfo.value, niquests.exceptions.RequestException)
            assert isinstance(excinfo.value, JSONDecodeError)
            assert await r.text == text
            assert excinfo.value.doc == (text or "")
            if text:
                assert text not in str(excinfo.value)


def test_binary_response_text():
    with json_response_server(bytes(range(256))) as (host, port):
        r = niquests.get(f"http://{host}:{port}/")
        assert r.text is None
        with pytest.raises(niquests.exceptions.JSONDecodeError):
            r.json()
        assert r.encoding is None
        assert r.text is None


@pytest.mark.asyncio
async def test_async_binary_response_text():
    with json_response_server(bytes(range(256))) as (host, port):
        async with niquests.AsyncSession() as s:
            async with await s.get(f"http://{host}:{port}/", stream=True) as r:
                assert await r.text is None
                with pytest.raises(niquests.exceptions.JSONDecodeError):
                    await r.json()
                assert r.encoding is None
                assert await r.text is None


@pytest.mark.parametrize("content_type", ("application/json", "application/octet-stream"))
def test_json_utf8_replacement(content_type):
    with json_response_server(b'{"value":"\xff"}', content_type) as (host, port):
        r = niquests.get(f"http://{host}:{port}/")
        assert r.json() == {"value": "\ufffd"}
        assert r.text == '{"value":"\ufffd"}'


@pytest.mark.asyncio
@pytest.mark.parametrize("content_type", ("application/json", "application/octet-stream"))
async def test_async_json_utf8_replacement(content_type):
    with json_response_server(b'{"value":"\xff"}', content_type) as (host, port):
        async with niquests.AsyncSession() as s:
            async with await s.get(f"http://{host}:{port}/", stream=True) as r:
                assert await r.json() == {"value": "\ufffd"}
                assert await r.text == '{"value":"\ufffd"}'


@pytest.fixture(scope="module")
def tls_server(tmp_path_factory):
    import ssl
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from itertools import count
    from types import SimpleNamespace

    import trustme
    from cryptography.hazmat.primitives import serialization

    connections = count()
    paths = []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self):
            super().setup()
            self.connection_id = next(connections)

        def do_GET(self):
            paths.append(self.path)
            peer = self.connection.getpeercert(binary_form=True)
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.send_header("X-Connection", str(self.connection_id))
            self.send_header("X-TLS-Version", self.connection.version())
            self.send_header("X-Cipher", self.connection.cipher()[0])
            if peer:
                self.send_header("X-Client-Cert", hashlib.sha256(peer).hexdigest())
            self.end_headers()
            self.wfile.write(b"ok")

    directory = tmp_path_factory.mktemp("tls")
    ca = trustme.CA()
    server = ca.issue_cert("127.0.0.1", "tls.local")
    client = ca.create_child_ca().issue_cert("client.local")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.configure_cert(context)
    ca.configure_trust(context)
    context.verify_mode = ssl.CERT_OPTIONAL

    ca.cert_pem.write_to_path(directory / "ca.pem")
    trustme.CA().cert_pem.write_to_path(directory / "other-ca.pem")
    cert = b"".join(pem.bytes() for pem in client.cert_chain_pems)
    key = client.private_key_pem.bytes()
    encrypted = serialization.load_pem_private_key(key, password=None).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.BestAvailableEncryption(b"secret")
    )
    (directory / "client.pem").write_bytes(cert)
    (directory / "client.key").write_bytes(key)
    (directory / "encrypted.key").write_bytes(encrypted)
    (directory / "combined.pem").write_bytes(cert + key)
    ca.issue_cert("other.local").private_key_and_cert_chain_pem.write_to_path(directory / "other-client.pem")
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as httpd:
        httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
        worker = threading.Thread(target=httpd.serve_forever)
        worker.start()
        try:
            yield SimpleNamespace(
                url=f"https://127.0.0.1:{httpd.server_port}/",
                paths=paths,
                directory=directory,
                ca=str(directory / "ca.pem"),
                pem=ca.cert_pem.bytes(),
                der=ssl.PEM_cert_to_DER_cert(server.cert_chain_pems[0].bytes().decode()),
                fingerprint=hashlib.sha256(ssl.PEM_cert_to_DER_cert(client.cert_chain_pems[0].bytes().decode())).hexdigest(),
            )
        finally:
            httpd.shutdown()
            worker.join()


@pytest.fixture(params=["file", "text", "bytes", "sha1", "sha256"])
def server_trust(tls_server, request):
    if request.param == "file":
        return tls_server.ca
    if request.param == "text":
        return tls_server.pem.decode()
    if request.param == "bytes":
        return tls_server.pem
    return request.param + "_" + hashlib.new(request.param, tls_server.der).hexdigest()


def test_tls_server_trust(tls_server, server_trust):
    with niquests.Session(verify=server_trust, timeout=5) as session:
        first = session.get(tls_server.url)
        second = session.get(tls_server.url)
        assert first.content == second.content == b"ok"
        assert first.headers["X-Connection"] == second.headers["X-Connection"]


@pytest.mark.asyncio
async def test_async_tls_server_trust(tls_server, server_trust):
    async with niquests.AsyncSession(verify=server_trust, timeout=5) as session:
        first = await session.get(tls_server.url)
        second = await session.get(tls_server.url)
        assert first.content == second.content == b"ok"
        assert first.headers["X-Connection"] == second.headers["X-Connection"]


def test_tls_untrusted(tls_server, tmp_path):
    with niquests.Session(timeout=5) as session:
        with pytest.raises(niquests.exceptions.SSLError):
            session.get(tls_server.url, verify=str(tmp_path))
        assert session.get(tls_server.url, verify=tls_server.ca).content == b"ok"
        with pytest.raises(niquests.exceptions.SSLError, match="ingerprint"):
            session.get(tls_server.url, verify="sha256_" + "0" * 64)


@pytest.mark.asyncio
async def test_async_tls_untrusted(tls_server, tmp_path):
    async with niquests.AsyncSession(timeout=5) as session:
        with pytest.raises(niquests.exceptions.SSLError):
            await session.get(tls_server.url, verify=str(tmp_path))
        assert (await session.get(tls_server.url, verify=tls_server.ca)).content == b"ok"
        with pytest.raises(niquests.exceptions.SSLError, match="ingerprint"):
            await session.get(tls_server.url, verify="sha256_" + "0" * 64)
        with pytest.raises(OSError, match="TLS certificate file"):
            await session.get(tls_server.url, cert=str(tmp_path / "missing.pem"))
        with pytest.raises(OSError, match="TLS key file"):
            await session.get(tls_server.url, cert=(tls_server.ca, str(tmp_path / "missing.key")))


@pytest.fixture(params=["file", "files", "encrypted", "pem", "encrypted_pem", "combined_pem", "key_first"])
def client_cert(tls_server, request):
    cert = tls_server.directory / "client.pem"
    key = tls_server.directory / "client.key"
    encrypted = tls_server.directory / "encrypted.key"
    combined = tls_server.directory / "combined.pem"
    if request.param == "file":
        return str(combined)
    if request.param == "files":
        return str(cert), str(key)
    if request.param == "encrypted":
        return str(cert), str(encrypted), "secret"
    if request.param == "pem":
        return cert.read_text(), key.read_text()
    if request.param == "encrypted_pem":
        return cert.read_text(), encrypted.read_text(), "secret"
    if request.param == "key_first":
        return key.read_text() + cert.read_text()
    return combined.read_text()


def test_tls_client_certificate(tls_server, client_cert):
    with niquests.Session(verify=tls_server.ca, cert=client_cert, timeout=5) as session:
        first = session.get(tls_server.url)
        second = session.get(tls_server.url)
        assert first.headers["X-Client-Cert"] == second.headers["X-Client-Cert"] == tls_server.fingerprint
        assert first.headers["X-Connection"] == second.headers["X-Connection"]


@pytest.mark.asyncio
async def test_async_tls_client_certificate(tls_server, client_cert):
    async with niquests.AsyncSession(verify=tls_server.ca, cert=client_cert, timeout=5) as session:
        first = await session.get(tls_server.url)
        second = await session.get(tls_server.url)
        assert first.headers["X-Client-Cert"] == second.headers["X-Client-Cert"] == tls_server.fingerprint
        assert first.headers["X-Connection"] == second.headers["X-Connection"]


def test_tls_adapter_client_certificate(tls_server):
    class ClientAdapter(niquests.adapters.HTTPAdapter):
        def init_poolmanager(self, *args, **kwargs):
            super().init_poolmanager(*args, cert_file=str(tls_server.directory / "combined.pem"), **kwargs)

    with niquests.Session(verify=tls_server.ca, timeout=5) as session:
        session.mount(tls_server.url, ClientAdapter())
        first = session.get(tls_server.url)
        other = session.get(tls_server.url, cert=str(tls_server.directory / "other-client.pem"))
        restored = session.get(tls_server.url)
        assert first.headers["X-Client-Cert"] == restored.headers["X-Client-Cert"] == tls_server.fingerprint
        assert other.headers["X-Client-Cert"] != tls_server.fingerprint


@pytest.mark.asyncio
async def test_async_tls_adapter_client_certificate(tls_server):
    class ClientAdapter(niquests.adapters.AsyncHTTPAdapter):
        def cert_verify(self, conn, url, verify, cert):
            return super().cert_verify(conn, url, tls_server.ca, str(tls_server.directory / "combined.pem"))

    async with niquests.AsyncSession(timeout=5) as session:
        session.mount(tls_server.url, ClientAdapter())
        first = await session.get(tls_server.url)
        second = await session.get(tls_server.url)
        assert first.headers["X-Client-Cert"] == second.headers["X-Client-Cert"] == tls_server.fingerprint
        assert first.headers["X-Connection"] == second.headers["X-Connection"]


@pytest.fixture
def client_cert_keys(tls_server):
    cert = str(tls_server.directory / "client.pem")
    return (cert, str(tls_server.directory / "encrypted.key"), "secret"), (cert, str(tls_server.directory / "client.key"))


def test_tls_clear_key_password(tls_server, client_cert_keys):
    encrypted, plain = client_cert_keys
    with niquests.Session(verify=tls_server.ca, timeout=5) as session:
        first = session.get(tls_server.url, cert=encrypted, headers={"Connection": "close"})
        second = session.get(tls_server.url, cert=plain)
        assert first.headers["X-Client-Cert"] == second.headers["X-Client-Cert"] == tls_server.fingerprint
        pool = session.get_adapter(tls_server.url).get_connection(tls_server.url)
        assert pool.key_password is None


@pytest.mark.asyncio
async def test_async_tls_clear_key_password(tls_server, client_cert_keys):
    encrypted, plain = client_cert_keys
    async with niquests.AsyncSession(verify=tls_server.ca, timeout=5) as session:
        first = await session.get(tls_server.url, cert=encrypted, headers={"Connection": "close"})
        second = await session.get(tls_server.url, cert=plain)
        assert first.headers["X-Client-Cert"] == second.headers["X-Client-Cert"] == tls_server.fingerprint
        pool = await session.get_adapter(tls_server.url).get_connection(tls_server.url)
        assert pool.key_password is None


@pytest.fixture
def tls_backend_warning():
    if niquests.utils._supports_ssl_backend():
        return nullcontext()
    return pytest.warns(UserWarning, match="TLSConfiguration.backend")


def test_tls_missing_private_key(tls_server):
    with niquests.Session(verify=tls_server.ca, timeout=5) as session:
        with pytest.raises(niquests.exceptions.SSLError, match="private key"):
            session.get(tls_server.url, cert=(tls_server.directory / "client.pem").read_text())


@pytest.fixture(params=[False, "tls.local", "wrong.local"])
def tls_config(request):
    import ssl

    return niquests.TLSConfiguration(
        backend="ssl",
        min_version=ssl.TLSVersion.TLSv1_2,
        max_version=ssl.TLSVersion.TLSv1_2,
        ciphers="ECDHE+AESGCM",
        assert_hostname=request.param,
    )


def test_tls_configuration(tls_server, tls_config, tls_backend_warning):
    with tls_backend_warning, niquests.Session(verify=tls_server.ca, tls_configuration=tls_config, timeout=5) as session:
        if tls_config.assert_hostname == "wrong.local":
            with pytest.raises(niquests.exceptions.SSLError):
                session.get(tls_server.url)
            return
        r = session.get(tls_server.url)
        assert r.headers["X-TLS-Version"] == "TLSv1.2"
        assert "GCM" in r.headers["X-Cipher"]


@pytest.mark.asyncio
async def test_async_tls_configuration(tls_server, tls_config, tls_backend_warning):
    with tls_backend_warning:
        session = niquests.AsyncSession(verify=tls_server.ca, tls_configuration=tls_config, timeout=5)
    async with session:
        if tls_config.assert_hostname == "wrong.local":
            with pytest.raises(niquests.exceptions.SSLError):
                await session.get(tls_server.url)
            return
        r = await session.get(tls_server.url)
        assert r.headers["X-TLS-Version"] == "TLSv1.2"
        assert "GCM" in r.headers["X-Cipher"]


@pytest.mark.asyncio
@pytest.mark.parametrize("client", ["sync", "async"])
async def test_https_proxy_configuration(client, unused_tcp_port_factory):
    import ssl

    import trustme

    ca = trustme.CA()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ca.issue_cert("example.test").configure_cert(context)
    context.set_alpn_protocols(["h2", "http/1.1"])

    def handle(sock):
        sock.settimeout(5)
        peer = sock.getpeername()
        with sock.makefile("rb") as tunnel:
            connect = tunnel.readline()
            parse_headers(tunnel)
        sock.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")

        # Act as the HTTPS origin inside the tunnel.
        with context.wrap_socket(sock, server_side=True) as conn:
            with conn.makefile("rb") as stream:
                request = stream.readline()
                parse_headers(stream)
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
            return connect, peer, conn.version(), conn.selected_alpn_protocol(), request

    proxy = Server(handle, host="127.0.0.1")
    with proxy as (host, port):
        proxy_url = f"http://{host}:{port}"
        source = (host, unused_tcp_port_factory())
        kwargs = dict(
            proxies={"https": proxy_url},
            source_address=source,
            disable_http2=True,
            tls_configuration=niquests.TLSConfiguration(max_version=ssl.TLSVersion.TLSv1_2),
            verify=ca.cert_pem.bytes(),
            timeout=5,
        )
        url = "https://example.test/resource"
        if client == "sync":
            with niquests.Session(**kwargs) as session:
                session.trust_env = False
                response = session.get(url)
                assert proxy_url in repr(response.connection)
        else:
            async with niquests.AsyncSession(**kwargs) as session:
                session.trust_env = False
                response = await session.get(url)
                assert proxy_url in repr(response.connection)

    assert response.content == b"ok"
    connect, peer, version, protocol, request = proxy.handler_results[0]
    assert connect.startswith(b"CONNECT example.test:443 ")
    assert peer == source
    assert version == "TLSv1.2"
    assert protocol == "http/1.1"
    assert request == b"GET /resource HTTP/1.1\r\n"


@pytest.fixture(params=["ca", "pin"])
def initial_trust(tls_server, request):
    if request.param == "pin":
        return "sha1_" + hashlib.sha1(tls_server.der).hexdigest()
    return tls_server.ca


def test_tls_busy_pool(tls_server, initial_trust):
    pin = "sha256_" + hashlib.sha256(tls_server.der).hexdigest()
    with niquests.Session(verify=initial_trust, timeout=5) as session:
        with session.get(tls_server.url, stream=True) as first:
            with pytest.warns(SecurityWarning, match=r"127\.0\.0\.1.*previous TLS settings.*separate session"):
                second = session.get(tls_server.url, verify=pin)
                assert second.content == b"ok"
            assert first.content == b"ok"
        # Once the pool drains, repeating the new setting must clear the old connections.
        third = session.get(tls_server.url, verify=pin)
        assert third.headers["X-Connection"] not in (first.headers["X-Connection"], second.headers["X-Connection"])
        restored = session.get(tls_server.url, verify=initial_trust)
        assert restored.headers["X-Connection"] != third.headers["X-Connection"]


@pytest.mark.asyncio
async def test_async_tls_busy_pool(tls_server, initial_trust):
    pin = "sha256_" + hashlib.sha256(tls_server.der).hexdigest()
    async with niquests.AsyncSession(verify=initial_trust, timeout=5) as session:
        async with await session.get(tls_server.url, stream=True) as first:
            with pytest.warns(SecurityWarning, match=r"127\.0\.0\.1.*previous TLS settings.*separate session"):
                second = await session.get(tls_server.url, verify=pin)
                assert second.content == b"ok"
            assert await first.content == b"ok"
        third = await session.get(tls_server.url, verify=pin)
        assert third.headers["X-Connection"] not in (first.headers["X-Connection"], second.headers["X-Connection"])
        restored = await session.get(tls_server.url, verify=initial_trust)
        assert restored.headers["X-Connection"] != third.headers["X-Connection"]


def test_tls_adapter_fingerprint(tls_server):
    class PinnedAdapter(niquests.adapters.HTTPAdapter):
        def init_poolmanager(self, *args, **kwargs):
            super().init_poolmanager(*args, assert_fingerprint="0" * 64, **kwargs)

    pin = "sha256_" + hashlib.sha256(tls_server.der).hexdigest()
    with niquests.Session(verify=tls_server.ca, timeout=5) as session:
        session.mount(tls_server.url, PinnedAdapter())
        assert session.get(tls_server.url, verify=pin).content == b"ok"
        with pytest.raises(niquests.exceptions.SSLError, match="ingerprint"):
            session.get(tls_server.url)


@pytest.fixture(params=["pin", "disabled-to-pin", "ca-to-ca", "ca", "pem", "bytes", "disabled-to-default"])
def trust_change(tls_server, request):
    wrong_pin = "sha256_" + "0" * 64
    if request.param == "pin":
        return "sha256_" + hashlib.sha256(tls_server.der).hexdigest(), wrong_pin
    if request.param == "disabled-to-pin":
        return False, wrong_pin
    if request.param == "ca-to-ca":
        return tls_server.ca, tls_server.directory / "other-ca.pem"
    if request.param == "ca":
        return tls_server.ca, True
    if request.param == "pem":
        return tls_server.pem.decode(), True
    if request.param == "bytes":
        return tls_server.pem, True
    return False, True


def test_tls_trust_change(tls_server, trust_change):
    first, second = trust_change
    start = len(tls_server.paths)
    with niquests.Session(timeout=5) as fresh:
        fresh.trust_env = False
        with pytest.raises(niquests.exceptions.SSLError):
            fresh.get(tls_server.url + "fresh", verify=second)
    with niquests.Session(timeout=5) as session:
        session.trust_env = False
        with pytest.warns(InsecureRequestWarning) if first is False else nullcontext():
            assert session.get(tls_server.url + "first", verify=first).status_code == 200
        with pytest.raises(niquests.exceptions.SSLError):
            session.get(tls_server.url + "second", verify=second)
        assert session.get(tls_server.url + "recover", verify=tls_server.ca).content == b"ok"
    assert tls_server.paths[start:] == ["/first", "/recover"]


@pytest.mark.asyncio
async def test_async_tls_trust_change(tls_server, trust_change):
    first, second = trust_change
    start = len(tls_server.paths)
    async with niquests.AsyncSession(timeout=5) as fresh:
        fresh.trust_env = False
        with pytest.raises(niquests.exceptions.SSLError):
            await fresh.get(tls_server.url + "fresh", verify=second)
    async with niquests.AsyncSession(timeout=5) as session:
        session.trust_env = False
        with pytest.warns(InsecureRequestWarning) if first is False else nullcontext():
            assert (await session.get(tls_server.url + "first", verify=first)).status_code == 200
        with pytest.raises(niquests.exceptions.SSLError):
            await session.get(tls_server.url + "second", verify=second)
        assert (await session.get(tls_server.url + "recover", verify=tls_server.ca)).content == b"ok"
    assert tls_server.paths[start:] == ["/first", "/recover"]


def test_tls_client_certificate_is_per_request(tls_server, client_cert):
    with niquests.Session(verify=tls_server.ca, timeout=5) as session:
        first = session.get(tls_server.url, cert=client_cert)
        assert first.headers["X-Client-Cert"] == tls_server.fingerprint
        assert "X-Client-Cert" not in session.get(tls_server.url).headers
        assert session.get(tls_server.url, cert=client_cert).headers["X-Client-Cert"] == tls_server.fingerprint


@pytest.mark.asyncio
async def test_async_tls_client_certificate_is_per_request(tls_server, client_cert):
    async with niquests.AsyncSession(verify=tls_server.ca, timeout=5) as session:
        first = await session.get(tls_server.url, cert=client_cert)
        assert first.headers["X-Client-Cert"] == tls_server.fingerprint
        assert "X-Client-Cert" not in (await session.get(tls_server.url)).headers
        assert (await session.get(tls_server.url, cert=client_cert)).headers["X-Client-Cert"] == tls_server.fingerprint


def test_requests_adapter_migration(httpbin):
    adapters = pytest.importorskip("requests.adapters")
    with niquests.Session() as s:
        s.mount(httpbin(), adapters.HTTPAdapter())
        with pytest.raises(TypeError, match="Requests adapter into a Niquests session"):
            s.get(httpbin("get"))


@pytest.mark.asyncio
@pytest.mark.parametrize("client", ["sync", "async"])
@pytest.mark.parametrize(
    "timeouts",
    [{"connect": 3, "read": 5}, {"total": 5}, {"read": 5}, {}, {"connect": None, "read": None}],
    ids=["explicit", "total", "read", "defaults", "none"],
)
async def test_urllib3_retry_and_timeout(httpbin, client, timeouts):
    # Use upstream types when both packages are installed.
    try:
        from urllib3 import Retry, Timeout
    except ImportError:
        from urllib3_future import Retry, Timeout

    retries = Retry(total=1, status_forcelist=[503], raise_on_status=False)
    timeout = Timeout(**timeouts)
    url = httpbin("status/503")
    if client == "sync":
        with niquests.Session(retries=retries) as s:
            r = s.get(url, timeout=timeout)
    else:
        async with niquests.AsyncSession(retries=retries) as s:
            r = await s.get(url, timeout=timeout)

    assert r.status_code == 503
    assert [attempt.status for attempt in r.raw.retries.history] == [503]


@pytest.mark.parametrize("adapter", (niquests.adapters.HTTPAdapter, niquests.adapters.AsyncHTTPAdapter))
def test_negative_retries(adapter):
    with pytest.raises(ValueError, match="retries count"):
        adapter(max_retries=-1)


@pytest.fixture(
    params=[
        ("direct", 0, niquests.ConnectionError),
        ("direct", False, niquests.ConnectionError),
        ("direct", True, niquests.packages.urllib3.exceptions.ConnectTimeoutError),
        ("direct", niquests.RetryConfiguration(total=False), niquests.packages.urllib3.exceptions.ConnectTimeoutError),
        ("proxy", 0, niquests.exceptions.ProxyError),
        ("proxy", False, niquests.exceptions.ProxyError),
        ("proxy", niquests.RetryConfiguration(total=False), niquests.exceptions.ProxyError),
    ],
    ids=["direct", "direct-false", "direct-true", "direct-disabled", "proxy", "proxy-false", "proxy-disabled"],
)
def connect_failure(request):
    import socket

    route, retries, error = request.param
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}/"
        proxies = {"http": url} if route == "proxy" else {}
        yield url, retries, proxies, error


def test_connect_failure(connect_failure):
    url, retries, proxies, error = connect_failure
    with niquests.Session(retries=retries, timeout=(0.5, 1, 2)) as s:
        s.trust_env = False
        with pytest.raises(error):
            s.get(url, proxies=proxies)


@pytest.mark.asyncio
async def test_async_connect_failure(connect_failure):
    url, retries, proxies, error = connect_failure
    async with niquests.AsyncSession(retries=retries, timeout=(0.5, 1, 2)) as s:
        s.trust_env = False
        with pytest.raises(error):
            await s.get(url, proxies=proxies)


@pytest.mark.parametrize("retries", (False, niquests.RetryConfiguration(total=False)))
def test_untrusted_certificate_without_retries(tls_server, retries):
    with niquests.Session(retries=retries, timeout=5) as s:
        with pytest.raises(niquests.exceptions.SSLError):
            s.get(tls_server.url)


@pytest.mark.asyncio
@pytest.mark.parametrize("retries", (False, niquests.RetryConfiguration(total=False)))
async def test_async_untrusted_certificate_without_retries(tls_server, retries):
    async with niquests.AsyncSession(retries=retries, timeout=5) as s:
        with pytest.raises(niquests.exceptions.SSLError):
            await s.get(tls_server.url)


@pytest.mark.asyncio
async def test_async_invalid_request(httpbin):
    async with niquests.AsyncSession(timeout=5) as s:
        with pytest.raises(niquests.exceptions.InvalidURL):
            await s.get(httpbin("get"), proxies={"http": "http://127.0.0.1:80000"})
        with pytest.raises(niquests.exceptions.InvalidHeader):
            await s.get(httpbin("get"), headers={"foo": " bar"})


@pytest.mark.asyncio
async def test_async_invalid_retry_after():
    response = "HTTP/1.1 503 Service Unavailable\r\nRetry-After: bad\r\nContent-Length: 0\r\n\r\n"
    with Server.text_response_server(response, request_timeout=0.1) as (host, port):
        async with niquests.AsyncSession(retries=1, timeout=5) as s:
            with pytest.raises(niquests.exceptions.InvalidHeader, match="Retry-After"):
                await s.get(f"http://{host}:{port}/")


def test_wait_for_streamed_response(tls_server):
    from concurrent.futures import ThreadPoolExecutor, wait

    with niquests.Session(pool_maxsize=1, multiplexed=True, verify=tls_server.ca, timeout=5) as s:
        with ThreadPoolExecutor(max_workers=1) as executor:
            with s.get(tls_server.url, stream=True) as first:
                second = executor.submit(s.get, tls_server.url)
                done, _ = wait([second], timeout=0.05)
                assert not done
                assert first.content == b"ok"
            assert second.result(timeout=5).content == b"ok"


@pytest.mark.asyncio
async def test_async_wait_for_streamed_response(tls_server):
    import asyncio

    async with niquests.AsyncSession(pool_maxsize=1, multiplexed=True, verify=tls_server.ca, timeout=5) as s:
        async with await s.get(tls_server.url, stream=True) as first:
            second = asyncio.create_task(s.get(tls_server.url))
            done, _ = await asyncio.wait([second], timeout=0.05)
            assert not done
            assert await first.content == b"ok"
        assert (await asyncio.wait_for(second, timeout=5)).content == b"ok"


@pytest.fixture
def h2_server(request):
    """A loopback HTTP/2 peer with one stream per connection at a time."""
    import socket
    import ssl

    import trustme
    from jh2.config import H2Configuration
    from jh2.connection import H2Connection
    from jh2.events import DataReceived, RequestReceived
    from jh2.settings import SettingCodes

    mode = getattr(request, "param", "success")
    websocket = mode.startswith("ws_")
    if websocket:
        pytest.importorskip("wsproto")
        if mode in ("ws_eof", "ws_close", "ws_reset"):
            pytest.importorskip(
                "niquests.packages.urllib3", minversion="2.25.907", reason="Older transports loop on EOF waiting for credit"
            )
        if mode == "ws_tls":
            pytest.importorskip(
                "niquests.packages.urllib3", minversion="2.24.908", reason="Older WebSocket cleanup can mask the TLS error"
            )
        from wsproto.utilities import generate_accept_token

    ca = trustme.CA()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ca.issue_cert("127.0.0.1").configure_cert(context)
    context.set_alpn_protocols(["h2"])
    streams = []
    release = threading.Event()

    def close_tls(conn):
        # Send close_notify. The client may close before unwrap() reads its reply.
        conn.setblocking(False)
        with suppress(ssl.SSLWantReadError, ssl.SSLEOFError):
            conn.unwrap().close()

    def handler(sock):
        sock.settimeout(5)
        if mode == "proxy":
            with sock.makefile("rb") as tunnel:
                assert tunnel.readline().startswith(b"CONNECT ")
                parse_headers(tunnel)
            sock.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")

        if mode == "untrusted" and streams:
            trustme.CA().issue_cert("127.0.0.1").configure_cert(context)
            with pytest.raises(OSError):
                context.wrap_socket(sock, server_side=True).close()
            return

        with nullcontext(sock) if mode == "h2c" else context.wrap_socket(sock, server_side=True) as conn:
            h2 = H2Connection(config=H2Configuration(client_side=False))
            h2.initiate_connection()
            h2.update_settings({SettingCodes.MAX_CONCURRENT_STREAMS: 1})
            if websocket:
                # The first masked, one-byte message consumes seven bytes of credit.
                window = 7 if mode in ("ws_close", "ws_stall", "ws_reset") else 32
                h2.update_settings({SettingCodes.ENABLE_CONNECT_PROTOCOL: 1, SettingCodes.INITIAL_WINDOW_SIZE: window})
            conn.sendall(h2.data_to_send())
            while True:
                data = conn.recv(65535)
                if not data:
                    return
                for event in h2.receive_data(data):
                    if websocket and isinstance(event, DataReceived):
                        # Wait for the client's first frame so the upgrade has completed.
                        if mode == "ws_tls":
                            with socket.socket(fileno=conn.detach()) as plain:
                                plain.sendall(b"not a TLS record")
                                release.wait(5)
                        elif mode in ("ws_close", "ws_eof"):
                            close_tls(conn)
                        elif mode == "ws_reset":
                            h2.reset_stream(event.stream_id, error_code=8)
                            conn.sendall(h2.data_to_send())
                            release.wait(5)
                        elif mode in ("ws_timeout", "ws_stall"):
                            release.wait(5)  # Withhold WINDOW_UPDATE.
                        return
                    if not isinstance(event, RequestReceived):
                        continue
                    streams.append(event.stream_id)
                    if websocket:
                        key = dict(event.headers)[b"sec-websocket-key"]
                        h2.send_headers(
                            event.stream_id, [(b":status", b"200"), (b"sec-websocket-accept", generate_accept_token(key))]
                        )
                        continue
                    if mode == "disconnect":
                        close_tls(conn)
                        return
                    if mode == "timeout":
                        release.wait(5)
                        return
                    if mode == "hook" and len(streams) == 1:
                        # The client must release the only stream before the next request.
                        h2.send_headers(event.stream_id, [(":status", "200")])
                        continue
                    if mode in ("success", "h2c", "hook"):
                        headers = [(":status", "200")]
                    else:
                        headers = [(":status", "503"), ("retry-after", "bad" if mode == "invalid" else "0")]
                    h2.send_headers(event.stream_id, headers, end_stream=True)
                    if mode in ("refused", "proxy", "untrusted", "connect_timeout"):
                        # GOAWAY forces the retry onto a new connection.
                        if mode == "connect_timeout":
                            # On macOS a bound port without a listener makes connect time out.
                            server.server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                            server.server_sock.close()
                            reserved.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                            reserved.bind((host, port))
                        elif mode != "untrusted":
                            server.server_sock.close()
                        h2.close_connection()
                        conn.sendall(h2.data_to_send())
                        return
                conn.sendall(h2.data_to_send())
                if (mode == "invalid" and streams) or len(streams) == 2:
                    if mode == "hook":
                        server.server_sock.close()
                    release.wait(5)
                    return

    server = Server(handler, host="127.0.0.1", requests_to_handle=2 if mode in ("untrusted", "hook") else 1)
    with server as (host, port), socket.socket() as reserved:
        kwargs = {"multiplexed": True, "verify": ca.cert_pem.bytes(), "timeout": 0.5 if mode == "timeout" else 5}
        if mode == "connect_timeout":
            kwargs["timeout"] = (0.5, 2, 3)
        if mode == "proxy":
            kwargs["proxies"] = {"https": f"http://{host}:{port}"}
        scheme = "http" if mode == "h2c" else "https"
        if websocket:
            scheme = "wss+rfc8441"
            kwargs = {"verify": ca.cert_pem.bytes(), "timeout": (5, None if mode == "ws_tls" else 0.5)}
        try:
            yield f"{scheme}://{host}:{port}/", kwargs, streams
        finally:
            release.set()


xfail_ws_reset = pytest.mark.xfail(
    _urllib3_before_2_25_912,
    strict=True,
    raises=StreamClosedError,
    reason="urllib3-future writes to a reset HTTP/2 stream",
)


@pytest.mark.parametrize(
    "h2_server, method, args, expected",
    [
        ("ws_eof", "next_payload", (), niquests.exceptions.ChunkedEncodingError),
        ("ws_tls", "next_payload", (), niquests.exceptions.SSLError),
        ("ws_tls", "send_payload", (b"x" * 64,), niquests.exceptions.SSLError),
        ("ws_timeout", "send_payload", (b"x" * 64,), niquests.ReadTimeout),
        ("ws_eof", "send_payload", (b"x" * 64,), niquests.ConnectionError),
        pytest.param("ws_reset", "next_payload", (), niquests.exceptions.ChunkedEncodingError, marks=xfail_ws_reset),
        pytest.param("ws_reset", "send_payload", (b"x" * 64,), niquests.ConnectionError, marks=xfail_ws_reset),
        pytest.param("ws_reset", "close", (), niquests.ConnectionError, marks=xfail_ws_reset),
        pytest.param(
            "ws_close",
            "close",
            (),
            niquests.ConnectionError,
            marks=pytest.mark.xfail(
                _urllib3_before_2_25_912,
                strict=True,
                raises=AssertionError,
                reason="urllib3-future needs a second close after EOF",
            ),
        ),
        # Older transports report a timeout on close. Both must release the stream.
        ("ws_stall", "close", (), None),
    ],
    indirect=["h2_server"],
)
class TestH2WebSocketErrors:
    def test_sync(self, h2_server, method, args, expected):
        url, kwargs, _ = h2_server
        with niquests.Session(**kwargs) as session:
            with session.get(url) as r:
                assert r.raw.version == 20
                r.extension.send_payload(b"x")
                try:
                    with pytest.raises(expected) if expected else suppress(niquests.ReadTimeout):
                        getattr(r.extension, method)(*args)
                except StreamClosedError:
                    # The affected transport retries the failed write on response cleanup.
                    r.raw.connection.close()
                    raise
                if method == "close":
                    assert r.extension.closed

    @pytest.mark.asyncio
    async def test_async(self, h2_server, method, args, expected):
        url, kwargs, _ = h2_server
        async with niquests.AsyncSession(**kwargs) as session:
            async with await session.get(url) as r:
                assert r.raw.version == 20
                await r.extension.send_payload(b"x")
                try:
                    with pytest.raises(expected) if expected else suppress(niquests.ReadTimeout):
                        await getattr(r.extension, method)(*args)
                except StreamClosedError:
                    await r.raw.connection.close()
                    raise
                if method == "close":
                    assert r.extension.closed


@pytest.mark.parametrize("h2_server", ["h2c"], indirect=True)
def test_pickled_adapter_without_http1(h2_server):
    url, _, streams = h2_server
    with niquests.Session(disable_http1=True) as s:
        s.mount(url, pickle.loads(pickle.dumps(s.get_adapter(url))))
        r = s.get(url, timeout=5)
        assert r.status_code == 200
        assert r.raw.version == 20
        assert streams == [1]


@pytest.mark.asyncio
@pytest.mark.parametrize("h2_server", ["h2c"], indirect=True)
async def test_async_pickled_adapter_without_http1(h2_server):
    url, _, streams = h2_server
    async with niquests.AsyncSession(disable_http1=True) as s:
        s.mount(url, pickle.loads(pickle.dumps(s.get_adapter(url))))
        r = await s.get(url, timeout=5)
        assert r.status_code == 200
        assert r.raw.version == 20
        assert streams == [1]


@pytest.mark.asyncio
@pytest.mark.parametrize("h2_server", ["hook"], indirect=True)
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("client", ["sync", "async"])
async def test_h2_response_hook_failure(h2_server, client, stream):
    url, kwargs, streams = h2_server
    error = ValueError("hook failed")

    def fail(response):
        raise error

    if client == "sync":
        with niquests.Session(pool_maxsize=1, **kwargs) as s:
            first = s.get(url, hooks={"response": fail}, stream=stream)
            assert first.lazy
            with pytest.raises(ValueError) as exc:
                s.gather(first)
            assert first.raw.closed
            second = s.get(url)
            s.gather(second)
    else:
        async with niquests.AsyncSession(pool_maxsize=1, **kwargs) as s:
            first = await s.get(url, hooks={"response": fail}, stream=stream)
            assert first.lazy
            with pytest.raises(ValueError) as exc:
                await s.gather(first)
            assert first.raw.closed
            second = await s.get(url)
            await s.gather(second)

    assert exc.value is error
    assert second.status_code == 200
    # Older transports close the connection instead of resetting just the stream.
    assert streams in ([1, 3], [1, 1])


@pytest.mark.parametrize("explicit", [False, True])
def test_h2_gather_hook_attribute_error(h2_server, explicit):
    url, kwargs, _ = h2_server
    calls = []

    def fail(response):
        calls.append(response)
        raise AttributeError("hook failed")

    with niquests.Session(**kwargs) as s:
        response = s.get(url, hooks={"response": fail})
        assert response.lazy
        # Implicit resolution can hide AttributeError. Explicit gather must propagate it.
        if explicit:
            with pytest.raises(AttributeError, match="hook failed"):
                s.gather(response)
        else:
            assert response.status_code == 200
        assert calls == [response]


def test_response_subclass_still_work(h2_server):
    class CustomResponse(niquests.Response):
        __slots__ = ("_promise",)

    class CustomAdapter(niquests.adapters.HTTPAdapter):
        def build_response(self, req, resp):
            response = CustomResponse()
            response.request = req
            response.connection = self
            response._promise = resp
            resp.set_parameter("niquests_response", response)
            return response

    url, kwargs, _ = h2_server
    with niquests.Session(**kwargs) as s:
        s.mount(url, CustomAdapter())
        response = s.get(url)
        assert isinstance(response, CustomResponse)
        assert response.lazy
        assert response.status_code == 200
        assert not response.lazy


def test_h2_saturated_pool(h2_server):
    url, kwargs, streams = h2_server
    with niquests.Session(pool_maxsize=1, **kwargs) as s:
        first = s.get(url)
        assert first.lazy
        second = s.get(url)
        assert not first.lazy
        assert second.lazy
        s.gather()
        assert first.status_code == second.status_code == 200
        assert first.conn_info is not second.conn_info
        assert first.conn_info.http_version == second.conn_info.http_version
        assert streams == [1, 3]


@pytest.mark.asyncio
async def test_async_h2_saturated_pool(h2_server):
    url, kwargs, streams = h2_server
    async with niquests.AsyncSession(pool_maxsize=1, **kwargs) as s:
        first = await s.get(url)
        assert first.lazy
        second = await s.get(url)
        assert not first.lazy
        assert second.lazy
        await s.gather()
        assert first.status_code == second.status_code == 200
        assert first.conn_info is not second.conn_info
        assert first.conn_info.http_version == second.conn_info.http_version
        assert streams == [1, 3]


_gather_errors = pytest.mark.parametrize(
    "h2_server,retries,error",
    [
        ("disconnect", False, niquests.ConnectionError),
        ("timeout", False, niquests.ReadTimeout),
        ("invalid", 1, niquests.exceptions.InvalidHeader),
        ("refused", 1, niquests.ConnectionError),
        pytest.param(
            "connect_timeout",
            1,
            niquests.ConnectTimeout,
            marks=pytest.mark.skipif(sys.platform != "darwin", reason="Requires macOS behavior on a bound, non-listening port"),
        ),
        pytest.param(
            "refused",
            niquests.RetryConfiguration(total=1, connect=False),
            niquests.packages.urllib3.exceptions.NewConnectionError,
            id="refused-no-connect-retry",
        ),
        ("untrusted", 1, niquests.exceptions.SSLError),
        ("proxy", 1, niquests.exceptions.ProxyError),
        pytest.param(
            "proxy",
            niquests.RetryConfiguration(total=1, connect=False),
            niquests.exceptions.ProxyError,
            id="proxy-no-connect-retry",
        ),
    ],
    indirect=["h2_server"],
)


@_gather_errors
@pytest.mark.parametrize("targeted", (True, False))
def test_h2_gather_failure(h2_server, retries, error, targeted):
    url, kwargs, streams = h2_server
    with niquests.Session(retries=retries, **kwargs) as s:
        s.trust_env = False
        r = s.get(url)
        assert r.lazy
        with pytest.raises(error) as exc:
            if targeted:
                s.gather(r)
            else:
                s.gather()
        assert type(exc.value) is error
        assert streams == [1]


@pytest.mark.asyncio
@_gather_errors
@pytest.mark.parametrize("targeted", (True, False))
async def test_async_h2_gather_failure(h2_server, retries, error, targeted):
    url, kwargs, streams = h2_server
    async with niquests.AsyncSession(retries=retries, **kwargs) as s:
        s.trust_env = False
        r = await s.get(url)
        assert r.lazy
        with pytest.raises(error) as exc:
            if targeted:
                await s.gather(r)
            else:
                await s.gather()
        assert type(exc.value) is error
        assert streams == [1]
