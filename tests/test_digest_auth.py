from __future__ import annotations

import threading

import pytest

import niquests
from tests.testserver.server import Server, consume_socket_content

CHALLENGE = (
    b"HTTP/1.1 401 UNAUTHORIZED\r\n"
    b"Content-Length: 0\r\n"
    b'WWW-Authenticate: Digest realm="me@example.com", nonce="6bf5d6e4da1ce66918800195d6b9130d", qop="%s"\r\n\r\n'
)


def _unanswerable_challenge_server(received: list[bytes]):
    """Offers a challenge that HTTPDigestAuth cannot answer, and records every request it receives."""

    def handler(sock):
        received.append(consume_socket_content(sock, timeout=0.5))
        sock.send(CHALLENGE % b"unsupported")

        # A client that gives up leaves the connection idle, a client that retries sends a second request.
        received.append(consume_socket_content(sock, timeout=0.5))
        sock.send(CHALLENGE % b"unsupported")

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
