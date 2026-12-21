from __future__ import annotations

import asyncio
import gzip
import json
import os
import pickle
import sys
from http.client import parse_headers
from unittest import mock

import aiofiles
import pytest
from aiofiles.tempfile import NamedTemporaryFile

import niquests
from niquests import AsyncResponse, AsyncSession, Request, Response, RetryConfiguration
from niquests.auth import AsyncHTTPDigestAuth
from niquests.exceptions import MultiplexingError, ReadTimeout, RetryError, TooManyRedirects, UnrewindableBodyError

from .testserver.server import Server


@pytest.mark.asyncio
async def test_async_session_requires_async_context():
    async with AsyncSession() as session:
        with pytest.raises(SyntaxError, match="async with"), session:
            pytest.fail("A synchronous context should not be entered")


@pytest.mark.asyncio
async def test_async_non_prepared_request_error():
    async with AsyncSession() as session:
        with pytest.raises(ValueError, match="You can only send PreparedRequests"):
            await session.send(Request("GET", "/"))


@pytest.mark.asyncio
async def test_async_empty_response():
    async with AsyncResponse() as r:
        assert await r.content is None


@pytest.mark.asyncio
@pytest.mark.parametrize("buffered", (False, True))
async def test_async_response_trailers(buffered):
    server = Server.text_response_server(
        "HTTP/1.1 200 OK\r\n"
        "Transfer-Encoding: chunked\r\n"
        "Trailer: X-Count\r\n\r\n"
        "3\r\none\r\n3\r\ntwo\r\n0\r\nX-Count: 2\r\n\r\n"
    )
    with server as (host, port):
        async with await niquests.aget(f"http://{host}:{port}", stream=True) as r:
            assert not r.trailers
            assert not r.otrailers
            if buffered:
                assert await r.content == b"onetwo"
                r = pickle.loads(pickle.dumps(r))
            else:
                assert b"".join([chunk async for chunk in r]) == b"onetwo"
                assert r.download_progress is None
            assert r.trailers["X-Count"] == "2"
            assert str(r.otrailers.x_count) == "2"


@pytest.mark.asyncio
async def test_async_context_with_sync_stream(httpbin):
    with niquests.get(httpbin("get"), stream=True) as r:
        with pytest.raises(OSError, match="synchronous response"):
            async with r:
                assert r.status_code == 200


@pytest.mark.asyncio
async def test_async_session_json_encoder():
    value = object()
    encoded_values = []

    def encoder(obj):
        encoded_values.append(obj)
        return b'{"id":2}'

    async with AsyncSession(json_encoder=encoder) as session:
        request = session.prepare_request(Request("POST", "https://example.test", json=value))

    assert encoded_values == [value]
    assert request.body == b'{"id":2}'
    assert request.headers["Content-Type"] == "application/json;charset=utf-8"
    assert request.headers["Content-Length"] == "8"


@pytest.mark.asyncio
async def test_top_level_async_json_encoder_and_tls_configuration():
    captured = {}

    def encoder(obj):
        return b"{}"

    class FakeAsyncSession:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_value, traceback):
            pass

        async def request(self, *args, **kwargs):
            return object()

    tls_configuration = niquests.TLSConfiguration()

    with mock.patch("niquests.async_api.AsyncSession", FakeAsyncSession):
        await niquests.apost(
            "https://example.test",
            json=object(),
            json_encoder=encoder,
            tls_configuration=tls_configuration,
        )

    assert captured["json_encoder"] is encoder
    assert captured["tls_configuration"] is tls_configuration


@pytest.mark.asyncio
async def test_async_digest_auth_ignores_basic_challenge(httpbin):
    r = await niquests.aget(httpbin("basic-auth", "user", "pass"), auth=AsyncHTTPDigestAuth("user", "pass"))
    assert r.status_code == 401
    assert not r.history
    assert "Authorization" not in r.request.headers


@pytest.mark.asyncio
@pytest.mark.parametrize("qop", ["auth", "auth-int"])
async def test_async_digest_auth_reuses_nonce(httpbin, qop):
    async with AsyncSession(auth=AsyncHTTPDigestAuth("user", "pass")) as s:
        url = httpbin("digest-auth", qop, "user", "pass", "SHA-256")
        r = await s.get(url)
        assert r.status_code == 200
        assert [response.status_code for response in r.history] == [401]
        assert "nc=00000001" in r.request.headers["Authorization"]

        r = await s.get(url, data=bytearray(b"new body"))
        assert r.status_code == 200
        assert not r.history
        assert "nc=00000002" in r.request.headers["Authorization"]


@pytest.mark.asyncio
@pytest.mark.parametrize("client", ["sync", "async"])
async def test_digest_auth_int_does_not_replay_gzip_pipe(client):
    def handler(sock):
        sock.settimeout(5)
        with sock.makefile("rb") as stream:
            stream.readline()
            headers = parse_headers(stream)
            # Closing with unread upload bytes can reset the connection before the client receives the 401.
            body = stream.read(int(headers.get("Content-Length", 0)))
        authorized = "Authorization" in headers
        if authorized:
            reply = b"200 OK"
        else:
            reply = b'401 Unauthorized\r\nWWW-Authenticate: Digest realm="test", nonce="abc", algorithm=SHA-256, qop="auth-int"'
        sock.sendall(b"HTTP/1.1 " + reply + b"\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
        return authorized, body

    server = Server(handler, requests_to_handle=3)
    reader, writer = os.pipe()
    with os.fdopen(writer, "wb") as out:
        out.write(gzip.compress(b"payload"))
    with os.fdopen(reader, "rb") as raw, gzip.GzipFile(fileobj=raw) as pipe, server as (host, port):
        url = f"http://{host}:{port}/"
        headers = {"Content-Length": "7"}
        if client == "sync":
            with niquests.Session(auth=niquests.auth.HTTPDigestAuth("user", "pass")) as s:
                assert s.get(url).status_code == 200
                r = s.get(url, headers=headers, data=pipe)
        else:
            async with AsyncSession(auth=AsyncHTTPDigestAuth("user", "pass")) as s:
                assert (await s.get(url)).status_code == 200
                r = await s.get(url, headers=headers, data=aiofiles.threadpool.wrap(pipe))
        assert r.status_code == 401
        assert not r.history
        assert "Authorization" not in r.request.headers
    assert server.handler_results == [(False, b""), (True, b""), (False, b"payload")]


@pytest.mark.asyncio
async def test_async_digest_auth_file_without_challenge(httpbin):
    async with NamedTemporaryFile() as fp:
        await fp.write(b"payload")
        await fp.seek(0)
        r = await niquests.apost(httpbin("post"), data=fp, auth=AsyncHTTPDigestAuth("user", "pass"))
        assert r.status_code == 200
        upload = r.json()
        assert upload["data"] == "payload"
        assert "Authorization" not in upload["headers"]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", (307, 308))
@pytest.mark.parametrize("async_file, offset", ((False, 5), (True, 0), (True, 5), (True, 12)))
async def test_async_redirect_with_seekable_file(tmp_path, status, async_file, offset):
    def handler(sock):
        sock.settimeout(5)
        with sock.makefile("rb") as stream:
            line = stream.readline()
            headers = parse_headers(stream)
            body = stream.read(int(headers["Content-Length"]))
        reply = b"200 OK" if b" /target " in line else f"{status} Redirect\r\nLocation: /target".encode()
        sock.sendall(b"HTTP/1.1 " + reply + b"\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
        return line, headers["Content-Length"], body

    path = tmp_path / "upload"
    data = b"skip-payload"
    path.write_bytes(data)
    server = Server(handler, requests_to_handle=2)
    with server as (host, port):
        url = f"http://{host}:{port}/start"
        if async_file:
            async with aiofiles.open(path, "rb") as fp:
                await fp.seek(offset)
                r = await niquests.apost(url, data=fp)
        else:
            with path.open("rb") as fp:
                fp.seek(offset)
                r = await niquests.apost(url, data=fp)

    assert r.status_code == 200
    assert [hop.status_code for hop in r.history] == [status]
    assert r.history[0].is_permanent_redirect is (status == 308)
    expected = data[offset:]
    assert server.handler_results == [
        (b"POST /start HTTP/1.1\r\n", str(len(expected)), expected),
        (b"POST /target HTTP/1.1\r\n", str(len(expected)), expected),
    ]


@pytest.mark.asyncio
async def test_async_send_partially_read_file(httpbin):
    async with NamedTemporaryFile() as fp, AsyncSession() as s:
        await fp.write(b"skip-payload")
        await fp.seek(5)
        req = s.prepare_request(Request("POST", httpbin("post"), data=fp))
        r = await s.send(req)
        assert r.json()["data"] == "payload"
        assert r.request.headers["Content-Length"] == "7"


@pytest.mark.asyncio
async def test_async_gzip_upload_with_known_length(httpbin, tmp_path):
    path = tmp_path / "upload.gz"
    path.write_bytes(gzip.compress(b"skip-payload"))
    with gzip.open(path, "rb") as stream:
        fp = aiofiles.threadpool.wrap(stream)
        assert await fp.read(5) == b"skip-"
        r = await niquests.apost(httpbin("post"), data=fp, headers={"Content-Length": "7"})
    assert r.json()["data"] == "payload"
    assert r.request.headers["Content-Length"] == "7"
    assert "Transfer-Encoding" not in r.request.headers


@pytest.mark.asyncio
@pytest.mark.parametrize("client", ["sync", "async"])
@pytest.mark.parametrize("compressed", (False, True))
async def test_redirect_with_pipe(client, compressed):
    server = Server.text_response_server(
        "HTTP/1.1 307 Temporary Redirect\r\nLocation: /target\r\nContent-Length: 0\r\n\r\n", request_timeout=0.1
    )
    reader, writer = os.pipe()
    with os.fdopen(writer, "wb") as out:
        out.write(gzip.compress(b"payload") if compressed else b"payload")
    with os.fdopen(reader, "rb") as pipe:
        with gzip.GzipFile(fileobj=pipe) if compressed else pipe as stream:
            # On POSIX gzip reports a position but fails when it tries to seek.
            message = "error occurred when rewinding" if compressed and sys.platform != "win32" else "Unable to rewind"
            with server as (host, port), pytest.raises(UnrewindableBodyError, match=message):
                url = f"http://{host}:{port}/"
                if client == "sync":
                    niquests.post(url, data=stream)
                else:
                    await niquests.apost(url, data=aiofiles.threadpool.wrap(stream))
    assert b"payload" in server.handler_results[0]


@pytest.mark.asyncio
async def test_async_redirect_replaces_then_inherits_fragment(httpbin):
    target = httpbin("relative-redirect/1").split(":", 1)[1] + "#new"
    r = await niquests.aget(httpbin("redirect-to") + "#old", params={"url": target})
    assert [hop.url for hop in r.history[1:]] == [httpbin("relative-redirect/1") + "#new"]
    assert r.url == httpbin("get") + "#new"


@pytest.mark.asyncio
async def test_async_redirect_with_invalid_gzip(httpbin):
    response = f"HTTP/1.1 302 Found\r\nLocation: {httpbin('get')}\r\nContent-Encoding: gzip\r\nContent-Length: 3\r\n\r\nbad"
    with Server.text_response_server(response, request_timeout=0.1) as (host, port):
        r = await niquests.aget(f"http://{host}:{port}/")
    assert [hop.status_code for hop in r.history] == [302]
    assert r.status_code == 200
    assert r.url == httpbin("get")


@pytest.mark.asyncio
async def test_async_redirect_limit(httpbin):
    async with AsyncSession() as s:
        s.max_redirects = 1
        with pytest.raises(TooManyRedirects) as caught:
            await s.get(httpbin("relative-redirect/2"))
        assert caught.value.response.url == httpbin("relative-redirect/1")
        assert len(caught.value.response.history) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("raw", (True, False))
async def test_async_stream_gzip(httpbin, raw):
    async with AsyncSession() as s:
        async with await s.get(httpbin("gzip"), stream=True) as r:
            assert r.headers["Content-Encoding"] == "gzip"
            iterator = r.iter_raw if raw else r.iter_content
            with pytest.raises(TypeError):
                await iterator("1024")

            body = b"".join([chunk async for chunk in await iterator(16)])
            assert json.loads(gzip.decompress(body) if raw else body)["gzipped"] is True
            assert r.download_progress.total == int(r.headers["Content-Length"])
            assert r.download_progress.percentage == 100
            assert r.download_progress.is_completed
            assert not r.download_progress.any_error

            with pytest.raises(niquests.exceptions.StreamConsumedError):
                await iterator(16)
            with pytest.raises(RuntimeError, match="already consumed"):
                await r.content


@pytest.mark.asyncio
@pytest.mark.parametrize("raw", (True, False))
async def test_async_empty_download_progress(httpbin, raw):
    async with AsyncSession() as s:
        async with await s.get(httpbin("status/200"), stream=True) as r:
            chunks = await r.iter_raw() if raw else await r.iter_content()
            assert [chunk async for chunk in chunks] == []
            assert r.download_progress.content_length == 0
            assert r.download_progress.percentage == 100
            assert r.download_progress.is_completed
            assert not r.download_progress.any_error


@pytest.mark.asyncio
async def test_async_stream_invalid_gzip(httpbin):
    async with AsyncSession() as s:
        async with await s.get(httpbin("response-headers?Content-Encoding=gzip"), stream=True) as r:
            chunks = await r.iter_content(16)
            with pytest.raises(niquests.exceptions.ContentDecodingError):
                await chunks.__anext__()
            assert r.download_progress.any_error
            assert not r.download_progress.is_completed


@pytest.mark.asyncio
async def test_async_content_invalid_gzip(httpbin):
    async with AsyncSession() as s:
        async with await s.get(httpbin("response-headers?Content-Encoding=gzip"), stream=True) as r:
            with pytest.raises(niquests.exceptions.ContentDecodingError):
                await r.content


@pytest.mark.usefixtures("requires_traefik_tls")
@pytest.mark.asyncio
class TestAsyncWithoutMultiplex:
    @pytest.fixture(autouse=True)
    def configure_local_stack(self, local_httpbin, traefik_resolver, traefik_ca_bundle):
        self.httpbin = local_httpbin
        self.ca_bundle = traefik_ca_bundle
        self.session_kwargs = {"resolver": traefik_resolver, "verify": traefik_ca_bundle}

    async def test_awaitable_get(self):
        async with AsyncSession(base_url=self.httpbin.https_url, **self.session_kwargs) as s:
            resp = await s.get("/get")

            assert resp.lazy is False
            assert resp.status_code == 200

    async def test_awaitable_redirect_chain(self):
        async with AsyncSession(**self.session_kwargs) as s:
            resp = await s.get(f"{self.httpbin.https_url}/redirect/2")

            assert resp.lazy is False
            assert resp.status_code == 200

    async def test_awaitable_redirect_chain_stream(self):
        async with AsyncSession(**self.session_kwargs) as s:
            resp = await s.get(f"{self.httpbin.https_url}/redirect/2", stream=True)

            assert resp.lazy is False
            assert resp.status_code == 200
            assert await resp.json()

    async def test_awaitable_response_context(self):
        async with AsyncSession(**self.session_kwargs) as s:
            async with await s.get(f"{self.httpbin.https_url}/get", stream=True) as resp:
                assert resp.lazy is False
                assert resp.status_code == 200
                assert await resp.json()

    async def test_async_session_cookie_dummylock(self):
        async with AsyncSession(**self.session_kwargs) as s:
            await s.get(f"{self.httpbin.https_url}/cookies/set?hello=world")
            assert len(s.cookies)
            assert "hello" in s.cookies

    async def test_concurrent_task_get(self):
        async def emit():
            responses = []

            async with AsyncSession(**self.session_kwargs) as s:
                responses.append(await s.get(f"{self.httpbin.https_url}/get"))
                responses.append(await s.get(f"{self.httpbin.https_url}/delay/5"))

            return responses

        foo = asyncio.create_task(emit())
        bar = asyncio.create_task(emit())

        responses_foo = await foo
        responses_bar = await bar

        assert len(responses_foo) == 2
        assert len(responses_bar) == 2

        assert all(r.status_code == 200 for r in responses_foo + responses_bar)

    async def test_with_async_iterable(self):
        async with AsyncSession(**self.session_kwargs) as s:

            async def fake_aiter():
                await asyncio.sleep(0.01)
                yield b"foo"
                await asyncio.sleep(0.01)
                yield b"bar"

            r = await s.post(f"{self.httpbin.https_url}/post", data=fake_aiter())

            assert r.status_code == 200
            assert r.json()["data"] == "data:application/octet-stream;base64,Zm9vYmFy"

    async def test_with_async_auth(self):
        async with AsyncSession(**self.session_kwargs) as s:

            async def fake_aauth(p):
                await asyncio.sleep(0.01)
                p.headers["X-Async-Auth"] = "foobar"
                return p

            r = await s.get(f"{self.httpbin.https_url}/get", auth=fake_aauth)

            assert r.status_code == 200
            assert "X-Async-Auth" in r.json()["headers"]

    async def test_iter_line(self) -> None:
        async with AsyncSession(**self.session_kwargs) as s:
            r = await s.get(f"{self.httpbin.https_url}/html", stream=True)
            content = b""

            async for line in r.iter_lines():
                assert isinstance(line, bytes)
                content += line

            assert content
            assert b"Herman Melville - Moby-Dick" in content

    async def test_iter_line_decode(self) -> None:
        async with AsyncSession(**self.session_kwargs) as s:
            r = await s.get(f"{self.httpbin.https_url}/html", stream=True)
            content = ""

            async for line in r.iter_lines(decode_unicode=True):
                assert isinstance(line, str)
                content += line

            assert content
            assert "Herman Melville - Moby-Dick" in content

    async def test_explicit_close_in_streaming_response(self) -> None:
        async with AsyncSession(**self.session_kwargs) as s:
            try:
                r = await s.get(f"{self.httpbin.https_url}/html", stream=True)
            finally:
                await r.close()

    async def test_post_awaitable_body_seek_tell(self) -> None:
        async with AsyncSession(**self.session_kwargs) as s:
            async with NamedTemporaryFile() as fp:
                await fp.write(b"foobar" * 128)
                await fp.seek(0)

                r = await s.post(f"{self.httpbin.https_url}/post", data=fp)

                assert r.request._body_position == 0

    async def test_pre_request_fired_on_send(self):
        """Regression: pre_request must also fire when calling
        AsyncSession.send() directly with a manually-prepared PreparedRequest
        (jawah/niquests#389)."""
        import niquests

        call_count = 0

        def hook(*args, **kwargs):
            nonlocal call_count
            call_count += 1

        async with AsyncSession(**self.session_kwargs) as s:
            req = niquests.Request(
                "GET",
                f"{self.httpbin.https_url}/get",
                hooks={"pre_request": [hook]},
            )
            await s.send(req.prepare(), verify=self.ca_bundle)

            assert call_count == 1

            # Ensure no double-dispatch through the high-level API.
            call_count = 0
            await s.get(f"{self.httpbin.https_url}/get", hooks={"pre_request": [hook]})
            assert call_count == 1


@pytest.mark.usefixtures("requires_traefik_tls")
@pytest.mark.asyncio
class TestAsyncWithMultiplex:
    @pytest.fixture(autouse=True)
    def configure_local_stack(self, local_httpbin, traefik_resolver, traefik_ca_bundle):
        self.httpbin = local_httpbin
        self.ca_bundle = traefik_ca_bundle
        self.session_kwargs = {"resolver": traefik_resolver, "verify": traefik_ca_bundle}

    async def test_awaitable_get(self):
        async with AsyncSession(multiplexed=True, **self.session_kwargs) as s:
            resp = await s.get(f"{self.httpbin.https_url}/get")

            assert resp.lazy is True
            await s.gather()
            assert resp.status_code == 200

    async def test_close_pending_stream(self):
        async with AsyncSession(multiplexed=True, **self.session_kwargs) as s:
            resp = await s.get(f"{self.httpbin.https_url}/get", stream=True)
            assert resp.lazy
            await resp.close()
            assert not resp.lazy
            assert resp.raw.closed

            resp = await s.get(f"{self.httpbin.https_url}/get")
            await s.gather(resp)
            async with resp:
                assert resp.status_code == 200

    async def test_awaitable_redirect_with_lazy(self):
        async with AsyncSession(multiplexed=True, **self.session_kwargs) as s:
            resp = await s.get(f"{self.httpbin.https_url}/redirect/3")

            assert resp.lazy is True
            await s.gather()
            assert resp.status_code == 200

    async def test_awaitable_redirect_direct_access_with_lazy(self):
        async with AsyncSession(multiplexed=True, **self.session_kwargs) as s:
            resp = await s.get(f"{self.httpbin.https_url}/redirect/3")

            assert resp.lazy is True

            with pytest.raises(MultiplexingError):
                resp.status_code

            await s.gather(resp)

            assert resp.status_code == 200
            assert len(resp.history) == 3
            assert all(isinstance(_, Response) for _ in resp.history)

    async def test_gather_selected_responses(self):
        async with AsyncSession(multiplexed=True, **self.session_kwargs) as s:
            first = await s.get(f"{self.httpbin.https_url}/status/201")
            second = await s.get(f"{self.httpbin.https_url}/status/202")
            third = await s.get(f"{self.httpbin.https_url}/status/204")

            await s.gather(second, first, max_fetch=1)
            assert first.lazy and third.lazy
            assert not second.lazy
            assert second.status_code == 202

            await s.gather(second, first)
            assert not first.lazy
            assert first.status_code == 201
            assert third.lazy

            await s.gather(max_fetch=1)
            assert not third.lazy
            assert third.status_code == 204

    async def test_gather_another_sessions_response(self):
        kwargs = dict(multiplexed=True, **self.session_kwargs)
        async with AsyncSession(**kwargs) as s, AsyncSession(**kwargs) as other:
            first = await s.get(f"{self.httpbin.https_url}/status/201")
            second = await other.get(f"{self.httpbin.https_url}/status/202")

            with pytest.raises(MultiplexingError):
                await s.gather(second)
            assert first.lazy and second.lazy

            await s.gather(first)
            await other.gather(second)
            assert first.status_code == 201
            assert second.status_code == 202

    @pytest.mark.parametrize("targeted, total", [(True, 1), (False, 0)])
    async def test_gather_status_retry_exhausted(self, targeted, total):
        retries = RetryConfiguration(total=total, status_forcelist=[503])
        async with AsyncSession(multiplexed=True, retries=retries, **self.session_kwargs) as s:
            resp = await s.get(f"{self.httpbin.https_url}/status/503")
            assert resp.lazy
            with pytest.raises(RetryError, match="503"):
                if targeted:
                    await s.gather(resp)
                else:
                    await s.gather()

    async def test_gather_read_timeout(self):
        async with AsyncSession(multiplexed=True, retries=False, **self.session_kwargs) as s:
            resp = await s.get(f"{self.httpbin.https_url}/delay/2", timeout=(5, 0.25))
            assert resp.lazy
            with pytest.raises(ReadTimeout):
                await s.gather(resp)

    @pytest.mark.parametrize("targeted", (True, False))
    async def test_gather_limited_redirect(self, targeted):
        seen = []

        async def record(response, **kwargs):
            seen.append(response)

        async with AsyncSession(multiplexed=True, **self.session_kwargs) as s:
            resp = await s.get(f"{self.httpbin.https_url}/redirect/2", hooks={"response": [record]})
            if targeted:
                other = await s.get(f"{self.httpbin.https_url}/status/204")
                await s.gather(resp, other, max_fetch=1)
            else:
                await s.gather(max_fetch=1)

            assert not resp.lazy
            assert resp.status_code == 200
            assert [r.status_code for r in seen] == [302, 302, 200]
            assert seen == [*resp.history, resp]
            assert resp.json()["url"].endswith("/get")
            if targeted:
                assert other.lazy
                await s.gather(other)
                assert other.status_code == 204

    async def test_multiplexed_redirect_hooks(self):
        seen = []

        async def record(response, **kwargs):
            seen.append((response.status_code, response.url))

        async with AsyncSession(multiplexed=True, **self.session_kwargs) as s:
            resp = await s.get(f"{self.httpbin.https_url}/redirect/1", stream=True, hooks={"response": [record]})
            await s.gather()
            assert seen == [(302, f"{self.httpbin.https_url}/redirect/1"), (200, f"{self.httpbin.https_url}/get")]
            assert not resp._content_consumed
            assert await resp.json()

    async def test_redirect_hook_can_stop_redirect(self):
        async def stop_redirect(response, **kwargs):
            response.headers.pop("location")

        async with AsyncSession(multiplexed=True, **self.session_kwargs) as s:
            resp = await s.get(f"{self.httpbin.https_url}/redirect/1", hooks={"response": [stop_redirect]})
            await s.gather()
            assert resp.status_code == 302
            assert not resp.is_redirect
            assert not resp.history
            assert not isinstance(resp, AsyncResponse)

    async def test_multiplexed_hook_redirect_cookies(self):
        async with AsyncSession(**self.session_kwargs) as other:

            async def follow_redirect(response, **kwargs):
                return await other.get(response.headers["location"])

            async with AsyncSession(multiplexed=True, **self.session_kwargs) as s:
                resp = await s.get(
                    f"{self.httpbin.https_url}/redirect-to",
                    params={"url": f"{self.httpbin.https_url}/cookies/set?hello=world"},
                    hooks={"response": [follow_redirect]},
                )
                await s.gather(resp)
                assert resp.status_code == 200
                assert len(resp.history) == 1
                assert s.cookies["hello"] == "world"
                assert resp.json()["cookies"]["hello"] == "world"

    async def test_gather_redirect_disabled(self):
        async with AsyncSession(multiplexed=True, **self.session_kwargs) as s:
            resp = await s.get(f"{self.httpbin.https_url}/redirect/1", allow_redirects=False)
            await s.gather(resp)
            assert resp.status_code == 302
            assert not resp.history
            assert resp.next.url == f"{self.httpbin.https_url}/get"

    async def test_gather_redirect_limit(self):
        async with AsyncSession(multiplexed=True, **self.session_kwargs) as s:
            s.max_redirects = 1
            resp = await s.get(f"{self.httpbin.https_url}/redirect/3")
            assert resp.lazy
            with pytest.raises(TooManyRedirects):
                await s.gather()

    async def test_redirect_from_http1_to_http2(self):
        async with AsyncSession(multiplexed=True, disable_http3=True, **self.session_kwargs) as s:
            target = f"{self.httpbin.https_url}/get"
            resp = await s.get(f"{self.httpbin.http_url}/redirect-to", params={"url": target})
            assert not resp.lazy
            assert resp.status_code == 200
            assert resp.url == target
            assert resp.history[0].http_version == 11
            assert resp.http_version == 20

    async def test_gather_redirect_to_http1(self):
        async with AsyncSession(multiplexed=True, **self.session_kwargs) as s:
            resp = await s.get(f"{self.httpbin.https_url}/redirect-to", params={"url": f"{self.httpbin.http_url}/get"})
            with pytest.raises(MultiplexingError, match="non-multiplexed"):
                await s.gather(resp)

    async def test_lazy_response_pickling(self):
        async with AsyncSession(multiplexed=True, **self.session_kwargs) as s:
            resp = await s.get(f"{self.httpbin.https_url}/get")
            assert resp.lazy
            with pytest.raises(MultiplexingError):
                pickle.dumps(resp)

            await s.gather(resp)
            restored = pickle.loads(pickle.dumps(resp))
            assert restored.status_code == 200
            assert restored.json() == resp.json()

            resp = await s.get(f"{self.httpbin.https_url}/get", stream=True)
            assert resp.lazy
            with pytest.raises(MultiplexingError, match=r"await response\.content"):
                pickle.dumps(resp)

            content = await resp.content
            assert await pickle.loads(pickle.dumps(resp)).content == content

    async def test_awaitable_stream_redirect_direct_access_with_lazy(self):
        async with AsyncSession(multiplexed=True, **self.session_kwargs) as s:
            resp = await s.get(f"{self.httpbin.https_url}/redirect/3", stream=True)

            assert isinstance(resp, AsyncResponse)
            assert resp.lazy is True

            await resp.json()

            assert resp.lazy is False

            assert resp.status_code == 200
            assert len(resp.history) == 3
            assert all(isinstance(_, Response) for _ in resp.history)

    async def test_awaitable_get_direct_access_lazy(self):
        async with AsyncSession(multiplexed=True, **self.session_kwargs) as s:
            resp = await s.get(f"{self.httpbin.https_url}/get")

            assert resp.lazy is True
            assert isinstance(resp, Response)

            with pytest.raises(MultiplexingError):
                resp.status_code == 200

            await s.gather(resp)
            assert resp.status_code == 200

            resp = await s.get(f"{self.httpbin.https_url}/get", stream=True)

            assert isinstance(resp, AsyncResponse)

            with pytest.raises(MultiplexingError):
                resp.status_code

            await resp.content
            assert resp.status_code == 200

    async def test_concurrent_task_get(self):
        async def emit():
            responses = []

            async with AsyncSession(multiplexed=True, **self.session_kwargs) as s:
                responses.append(await s.get(f"{self.httpbin.https_url}/get"))
                responses.append(await s.get(f"{self.httpbin.https_url}/delay/5"))

                await s.gather()

            return responses

        foo = asyncio.create_task(emit())
        bar = asyncio.create_task(emit())

        responses_foo = await foo
        responses_bar = await bar

        assert len(responses_foo) == 2
        assert len(responses_bar) == 2

        assert all(r.status_code == 200 for r in responses_foo + responses_bar)

    async def test_with_stream_json(self):
        async with AsyncSession(**self.session_kwargs) as s:
            r = await s.get(f"{self.httpbin.https_url}/get", stream=True)
            assert isinstance(r, AsyncResponse)
            assert r.ok
            payload = await r.json()
            assert payload

    async def test_with_stream_text(self):
        async with AsyncSession(**self.session_kwargs) as s:
            r = await s.get(f"{self.httpbin.https_url}/get", stream=True)
            assert isinstance(r, AsyncResponse)
            assert r.ok
            payload = await r.text
            assert payload is not None

    async def test_with_stream_iter_decode(self):
        async with AsyncSession(**self.session_kwargs) as s:
            r = await s.get(f"{self.httpbin.https_url}/get", stream=True)
            assert isinstance(r, AsyncResponse)
            assert r.ok
            payload = ""

            async for chunk in await r.iter_content(16, decode_unicode=True):
                payload += chunk

            assert json.loads(payload)

    async def test_with_stream_iter_raw(self):
        async with AsyncSession(multiplexed=True, **self.session_kwargs) as s:
            r = await s.get(f"{self.httpbin.https_url}/gzip", stream=True)
            assert isinstance(r, AsyncResponse)
            assert r.lazy is True
            payload = b""

            async for chunk in await r.iter_raw(16):
                payload += chunk

            assert r.lazy is False
            assert r.ok
            assert json.loads(gzip.decompress(payload))["gzipped"] is True

    async def test_concurrent_task_get_with_stream(self):
        async def emit():
            responses = []

            async with AsyncSession(multiplexed=True, **self.session_kwargs) as s:
                responses.append(await s.get(f"{self.httpbin.https_url}/get", stream=True))
                responses.append(await s.get(f"{self.httpbin.https_url}/delay/5", stream=True))

                await s.gather()

                for response in responses:
                    await response.content

            return responses

        foo = asyncio.create_task(emit())
        bar = asyncio.create_task(emit())

        responses_foo = await foo
        responses_bar = await bar

        assert len(responses_foo) == 2
        assert len(responses_bar) == 2

        assert all(r.status_code == 200 for r in responses_foo + responses_bar)


@pytest.mark.asyncio
@pytest.mark.usefixtures("requires_wan")
async def test_async_early_response() -> None:
    received_early_response: bool = False

    async def callback_on_early(early_resp) -> None:
        nonlocal received_early_response
        if early_resp.status_code == 103:
            received_early_response = True

    async with AsyncSession() as s:
        resp = await s.get(
            "https://early-hints.fastlylabs.com/",
            hooks={"early_response": [callback_on_early]},
        )

        assert resp.status_code == 200
        assert received_early_response is True


@pytest.mark.asyncio
@pytest.mark.skipif(os.environ.get("CI") is None, reason="Worth nothing locally")
@pytest.mark.usefixtures("requires_wan")
async def test_async_happy_eyeballs() -> None:
    """Exercise Happy Eyeballs where CI has IPv6 addresses but no IPv6 route."""
    async with AsyncSession(resolver="doh+cloudflare://", happy_eyeballs=True) as s:
        r = await s.get("https://httpbingo.org/get")

        assert r.ok
