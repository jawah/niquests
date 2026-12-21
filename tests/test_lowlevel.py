from __future__ import annotations

import hashlib
import io
import sys
import threading
from http.client import parse_headers
from json import JSONDecodeError
from urllib.request import parse_http_list, parse_keqv_list

import pytest
from aiofiles.tempfile import NamedTemporaryFile

import niquests
from tests.testserver.server import Server, consume_socket_content

from .utils import override_environ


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

    with server as (host, port):
        url = f"http://{host}:{port}/"
        r = niquests.post(url, data=data, stream=True)
        close_server.set()  # release server block

    assert r.status_code == 200
    assert r.request.headers["Transfer-Encoding"] == "chunked"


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


@pytest.fixture(params=("SHA", "MD5-sess"))
def digest_upload(request):
    algorithm = request.param
    challenge = f'Digest realm="test", nonce="abc", algorithm={algorithm}'
    if algorithm == "MD5-sess":
        challenge += ', qop="auth,auth-int"'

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
    else:
        assert fields["qop"] == "auth"
        assert fields["nc"] == "00000001"
        cnonce = fields["cnonce"]
        credentials = hashlib.md5(b"user:test:pass").hexdigest()
        ha1 = hashlib.md5(f"{credentials}:abc:{cnonce}".encode()).hexdigest()
        ha2 = hashlib.md5(b"PUT:/upload?part=2").hexdigest()
        expected = hashlib.md5(f"{ha1}:abc:00000001:{cnonce}:auth:{ha2}".encode()).hexdigest()
        assert fields["response"] == expected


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
        '401 Unauthorized\r\nWWW-Authenticate: Digest realm="test", nonce="abc", qop="auth-int"',
    ],
    ids=["not-found", "basic", "auth-int"],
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
        # Reject the cached credentials and offer only auth-int.
        r = s.get(httpbin("digest-auth", "auth-int", "user", "changed"))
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
