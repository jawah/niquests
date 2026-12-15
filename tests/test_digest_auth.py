from __future__ import annotations

import hashlib
import io
import re
import threading

import pytest

import niquests
from tests.testserver.server import Server, consume_socket_content

CHALLENGE = (
    b"HTTP/1.1 401 UNAUTHORIZED\r\n"
    b"Content-Length: 0\r\n"
    b'WWW-Authenticate: Digest realm="me@example.com", nonce="6bf5d6e4da1ce66918800195d6b9130d", qop="%s"\r\n\r\n'
)


def _unanswerable_challenge_server(received: list[bytes], qop: bytes = b"unsupported"):
    """Offers a challenge that HTTPDigestAuth cannot answer, and records every request it receives."""

    def handler(sock):
        received.append(consume_socket_content(sock, timeout=0.5))
        sock.send(CHALLENGE % qop)

        # A client that gives up leaves the connection idle, a client that retries sends a second request.
        received.append(consume_socket_content(sock, timeout=0.5))
        sock.send(CHALLENGE % qop)

        return b""

    return handler


def test_digest_auth_does_not_retry_an_unanswerable_challenge():
    received: list[bytes] = []
    close_server = threading.Event()
    server = Server(_unanswerable_challenge_server(received), wait_to_close_event=close_server)

    with server as (host, port):
        r = niquests.get(f"http://{host}:{port}/", auth=niquests.auth.HTTPDigestAuth("user", "pass"))
        close_server.set()

    assert r.status_code == 401
    assert r.history == []
    assert [content for content in received[1:] if content] == []
    assert b"Authorization" not in received[0]


@pytest.mark.asyncio
async def test_async_digest_auth_does_not_retry_an_unanswerable_challenge():
    received: list[bytes] = []
    close_server = threading.Event()
    server = Server(_unanswerable_challenge_server(received), wait_to_close_event=close_server)

    with server as (host, port):
        async with niquests.AsyncSession() as session:
            r = await session.get(f"http://{host}:{port}/", auth=niquests.auth.AsyncHTTPDigestAuth("user", "pass"))
        close_server.set()

    assert r.status_code == 401
    assert r.history == []
    assert [content for content in received[1:] if content] == []
    assert b"Authorization" not in received[0]


def _auth_with_saved_nonce(auth: niquests.auth.HTTPDigestAuth, qop: str) -> None:
    auth.init_per_thread_state()
    state = auth._thread_local.get()
    state.last_nonce = "6bf5d6e4da1ce66918800195d6b9130d"
    state.chal = {"realm": "me@example.com", "nonce": "6bf5d6e4da1ce66918800195d6b9130d", "qop": qop}


def test_digest_auth_does_not_send_a_missing_header_preemptively():
    auth = niquests.auth.HTTPDigestAuth("user", "pass")
    _auth_with_saved_nonce(auth, "unsupported")
    request = niquests.Request("GET", "http://example.com/").prepare()

    auth(request)

    assert "Authorization" not in request.headers


@pytest.mark.asyncio
async def test_async_digest_auth_does_not_send_a_missing_header_preemptively():
    auth = niquests.auth.AsyncHTTPDigestAuth("user", "pass")
    _auth_with_saved_nonce(auth, "unsupported")
    request = niquests.Request("GET", "http://example.com/").prepare()

    await auth(request)

    assert "Authorization" not in request.headers


REALM = "me@example.com"
NONCE = "6bf5d6e4da1ce66918800195d6b9130d"
OPAQUE = "372825293d1c26955496c80ed6426e9e"
URL = "http://example.com/dir/index.html"
HASHES = {"MD5": "md5", "MD5-SESS": "md5", "SHA": "sha1", "SHA-256": "sha256", "SHA-512": "sha512"}


def _hash(algorithm: str, data: bytes) -> str:
    return hashlib.new(HASHES[algorithm], data).hexdigest()


def _parse_header(header: str) -> dict[str, str]:
    return dict(re.findall(r'(\w+)="?([^",]*)"?', header[len("Digest ") :]))


def _expected_response(algorithm: str, fields: dict[str, str], method: str, uri: str, body: bytes, qop: str) -> str:
    """Compute the RFC 7616 response independently of niquests."""
    ha1 = _hash(algorithm, f"user:{REALM}:pass".encode())
    if algorithm == "MD5-SESS":
        ha1 = _hash(algorithm, f"{ha1}:{NONCE}:{fields['cnonce']}".encode())
    a2 = f"{method}:{uri}"
    if qop == "auth-int":
        a2 += f":{_hash(algorithm, body)}"
    ha2 = _hash(algorithm, a2.encode())
    return _hash(algorithm, f"{ha1}:{NONCE}:{fields['nc']}:{fields['cnonce']}:{qop}:{ha2}".encode())


_NO_BODY = object()


def _build(chal_qop: str, algorithm: str = "MD5", method: str = "POST", body=_NO_BODY):
    auth = niquests.auth.HTTPDigestAuth("user", "pass")
    auth.init_per_thread_state()
    state = auth._thread_local.get()
    state.chal = {"realm": REALM, "nonce": NONCE, "opaque": OPAQUE, "algorithm": algorithm, "qop": chal_qop}

    if body is _NO_BODY:
        return auth.build_digest_header(method, URL)

    return auth.build_digest_header(method, URL, body)


@pytest.mark.parametrize("algorithm", list(HASHES))
@pytest.mark.parametrize("body", [b"Hello, world!", bytearray(b"Hello, world!"), "Hello, world!", "héllo", b"", None])
def test_digest_auth_qop_auth_int(algorithm: str, body: bytes | bytearray | str | None):
    header = _build("auth-int", algorithm, "POST", body)
    assert header is not None

    fields = _parse_header(header)
    assert fields["qop"] == "auth-int"
    assert fields["uri"] == "/dir/index.html"
    assert fields["nc"] == "00000001"

    entity_body = b"" if body is None else body.encode() if isinstance(body, str) else bytes(body)
    assert fields["response"] == _expected_response(algorithm, fields, "POST", fields["uri"], entity_body, "auth-int")


def test_digest_auth_qop_auth_int_depends_on_the_body():
    first = _parse_header(_build("auth-int", body=b"one") or "")
    second = _parse_header(_build("auth-int", body=b"two") or "")

    assert first["response"] == _expected_response("MD5", first, "POST", first["uri"], b"one", "auth-int")
    assert second["response"] == _expected_response("MD5", second, "POST", second["uri"], b"two", "auth-int")
    assert first["response"] != _expected_response("MD5", first, "POST", first["uri"], b"two", "auth-int")


@pytest.mark.parametrize(
    "qop", ["auth", "auth,auth-int", "auth, auth-int", "auth-int,auth", "auth-int, auth", " auth-int , auth "]
)
def test_digest_auth_prefers_auth_over_auth_int(qop: str):
    header = _build(qop)
    assert header is not None

    fields = _parse_header(header)
    assert fields["qop"] == "auth"
    assert fields["response"] == _expected_response("MD5", fields, "POST", fields["uri"], b"Hello, world!", "auth")


@pytest.mark.parametrize("qop", ["unknown", "auth-conf"])
def test_digest_auth_unsupported_qop(qop: str):
    assert _build(qop) is None


@pytest.mark.parametrize("body", [io.BytesIO(b"Hello, world!"), iter([b"Hello, ", b"world!"])])
def test_digest_auth_int_only_hashes_bodies_held_in_memory(body):
    assert _build("auth-int", body=body) is None


def _digest_server(qop: str, seen: list[bytes], followup: bool = False, first: list[bytes] | None = None):
    def handler(sock):
        request_content = consume_socket_content(sock, timeout=0.5)
        if first is not None:
            first.append(request_content)
        sock.send(CHALLENGE % qop.encode())

        request_content = consume_socket_content(sock, timeout=0.5)
        seen.append(request_content)
        sock.send(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")

        if followup:
            # The nonce is remembered, the next request is expected to be authenticated straight away.
            seen.append(consume_socket_content(sock, timeout=0.5))
            sock.send(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")

        return request_content

    return handler


def _authorization_fields(request_content: bytes) -> dict[str, str]:
    authorization = re.search(rb"Authorization: (Digest [^\r\n]+)", request_content)
    assert authorization is not None, request_content
    return _parse_header(authorization.group(1).decode())


def _assert_answers_auth_int(request_content: bytes, body: bytes, nc: str = "00000001"):
    fields = _authorization_fields(request_content)

    assert fields["qop"] == "auth-int"
    assert fields["nc"] == nc
    assert fields["response"] == _expected_response("MD5", fields, "POST", "/", body, "auth-int")
    assert request_content.endswith(body)


def test_digest_auth_int_answers_with_the_request_body():
    seen: list[bytes] = []
    first: list[bytes] = []
    close_server = threading.Event()
    server = Server(_digest_server("auth-int", seen, first=first), wait_to_close_event=close_server)

    with server as (host, port):
        r = niquests.post(f"http://{host}:{port}/", data=b"Hello, world!", auth=niquests.auth.HTTPDigestAuth("user", "pass"))
        close_server.set()

    assert r.status_code == 200
    assert b"Authorization:" not in first[0]
    _assert_answers_auth_int(seen[0], b"Hello, world!")


def test_digest_auth_int_hashes_the_body_of_later_requests():
    seen: list[bytes] = []
    close_server = threading.Event()
    server = Server(_digest_server("auth-int", seen, followup=True), wait_to_close_event=close_server)

    with server as (host, port):
        with niquests.Session() as session:
            session.auth = niquests.auth.HTTPDigestAuth("user", "pass")
            first = session.post(f"http://{host}:{port}/", data=b"first body")
            second = session.post(f"http://{host}:{port}/", data=b"second body")
        close_server.set()

    assert first.status_code == second.status_code == 200
    assert second.history == []
    _assert_answers_auth_int(seen[0], b"first body")
    _assert_answers_auth_int(seen[1], b"second body", nc="00000002")


@pytest.mark.asyncio
async def test_async_digest_auth_int_hashes_the_body_of_later_requests():
    seen: list[bytes] = []
    close_server = threading.Event()
    server = Server(_digest_server("auth-int", seen, followup=True), wait_to_close_event=close_server)

    with server as (host, port):
        async with niquests.AsyncSession() as session:
            session.auth = niquests.auth.AsyncHTTPDigestAuth("user", "pass")
            first = await session.post(f"http://{host}:{port}/", data=b"first body")
            second = await session.post(f"http://{host}:{port}/", data=b"second body")
        close_server.set()

    assert first.status_code == second.status_code == 200
    assert second.history == []
    _assert_answers_auth_int(seen[0], b"first body")
    _assert_answers_auth_int(seen[1], b"second body", nc="00000002")


def test_digest_auth_int_hashes_the_utf8_bytes_of_a_str_body():
    seen: list[bytes] = []
    close_server = threading.Event()
    server = Server(_digest_server("auth-int", seen), wait_to_close_event=close_server)

    with server as (host, port):
        r = niquests.post(f"http://{host}:{port}/", data="héllo €", auth=niquests.auth.HTTPDigestAuth("user", "pass"))
        close_server.set()

    assert r.status_code == 200
    _assert_answers_auth_int(seen[0], "héllo €".encode())


class _LegacyHTTPDigestAuth(niquests.auth.HTTPDigestAuth):
    """Overrides build_digest_header() with the two arguments it had before the body was added."""

    def build_digest_header(self, method, url):
        return super().build_digest_header(method, url)


class _LegacyAsyncHTTPDigestAuth(niquests.auth.AsyncHTTPDigestAuth):
    def build_digest_header(self, method, url):
        return super().build_digest_header(method, url)


def test_digest_auth_subclass_with_the_two_argument_override_still_authenticates():
    seen: list[bytes] = []
    close_server = threading.Event()
    server = Server(_digest_server("auth", seen), wait_to_close_event=close_server)

    with server as (host, port):
        r = niquests.post(f"http://{host}:{port}/", data=b"Hello, world!", auth=_LegacyHTTPDigestAuth("user", "pass"))
        close_server.set()

    assert r.status_code == 200
    assert _authorization_fields(seen[0])["qop"] == "auth"


@pytest.mark.asyncio
async def test_async_digest_auth_subclass_with_the_two_argument_override_still_authenticates():
    seen: list[bytes] = []
    close_server = threading.Event()
    server = Server(_digest_server("auth", seen), wait_to_close_event=close_server)

    with server as (host, port):
        async with niquests.AsyncSession() as session:
            r = await session.post(
                f"http://{host}:{port}/", data=b"Hello, world!", auth=_LegacyAsyncHTTPDigestAuth("user", "pass")
            )
        close_server.set()

    assert r.status_code == 200
    assert _authorization_fields(seen[0])["qop"] == "auth"


@pytest.mark.asyncio
async def test_async_digest_auth_int_answers_with_the_request_body():
    seen: list[bytes] = []
    close_server = threading.Event()
    server = Server(_digest_server("auth-int", seen), wait_to_close_event=close_server)

    with server as (host, port):
        async with niquests.AsyncSession() as session:
            r = await session.post(
                f"http://{host}:{port}/", data=b"Hello, world!", auth=niquests.auth.AsyncHTTPDigestAuth("user", "pass")
            )
        close_server.set()

    assert r.status_code == 200
    _assert_answers_auth_int(seen[0], b"Hello, world!")


def test_digest_auth_int_does_not_retry_when_the_body_cannot_be_hashed():
    received: list[bytes] = []
    close_server = threading.Event()
    server = Server(_unanswerable_challenge_server(received, qop=b"auth-int"), wait_to_close_event=close_server)

    with server as (host, port):
        r = niquests.post(f"http://{host}:{port}/", data=iter([b"a", b"b"]), auth=niquests.auth.HTTPDigestAuth("user", "pass"))
        close_server.set()

    assert r.status_code == 401
    assert r.history == []
    assert [content for content in received[1:] if content] == []


def test_digest_auth_int_does_not_send_a_missing_header_for_a_body_that_cannot_be_hashed():
    auth = niquests.auth.HTTPDigestAuth("user", "pass")
    _auth_with_saved_nonce(auth, "auth-int")
    request = niquests.Request("POST", "http://example.com/", data=io.BytesIO(b"Hello, world!")).prepare()

    auth(request)

    assert "Authorization" not in request.headers
