from __future__ import annotations

import pytest

from niquests import AsyncSession, Session
from niquests.exceptions import ContentDecodingError

from .testserver.server import Server


@pytest.fixture
def invalid_gzip_sse():
    server = Server.text_response_server(
        "HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nContent-Encoding: gzip\r\nContent-Length: 8\r\n\r\nnot-gzip",
        request_timeout=0.1,
    )
    with server as (host, port):
        yield f"psse://{host}:{port}/"


def test_sse_invalid_encoding(invalid_gzip_sse):
    with Session(timeout=5) as session:
        with session.get(invalid_gzip_sse) as response:
            with pytest.raises(ContentDecodingError):
                response.extension.next_payload()


@pytest.mark.asyncio
async def test_async_sse_invalid_encoding(invalid_gzip_sse):
    async with AsyncSession(timeout=5) as session:
        async with await session.get(invalid_gzip_sse) as response:
            with pytest.raises(ContentDecodingError):
                await response.extension.next_payload()


@pytest.mark.usefixtures("requires_traefik_tls")
class TestLiveSSE:
    def test_sync_sse_basic_example(self, local_httpbin, traefik_resolver, traefik_ca_bundle) -> None:
        with Session(resolver=traefik_resolver, verify=traefik_ca_bundle) as s:
            resp = s.get(local_httpbin.sse_url, verify=traefik_ca_bundle)

            assert resp.status_code == 200
            assert resp.extension is not None
            assert resp.extension.closed is False

            events = []

            while resp.extension.closed is False:
                events.append(resp.extension.next_payload())

            assert resp.extension.closed is True
            assert len(events) > 0
            assert events[-1] is None

    @pytest.mark.asyncio
    async def test_async_close_unread_sse(self, local_httpbin, traefik_resolver, traefik_ca_bundle) -> None:
        async with AsyncSession(resolver=traefik_resolver, verify=traefik_ca_bundle) as s:
            resp = await s.get(local_httpbin.sse_url)
            async with resp:
                with pytest.warns(UserWarning, match="async with response"):
                    resp.close()
                assert not resp.raw.closed
            assert resp.raw.closed

    @pytest.mark.asyncio
    async def test_async_sse_basic_example(self, local_httpbin, traefik_resolver, traefik_ca_bundle) -> None:
        async with AsyncSession(resolver=traefik_resolver, verify=traefik_ca_bundle) as s:
            resp = await s.get(local_httpbin.sse_url, verify=traefik_ca_bundle)

            assert resp.status_code == 200
            assert resp.extension is not None
            assert resp.extension.closed is False

            events = []

            while resp.extension.closed is False:
                events.append(await resp.extension.next_payload())

            assert resp.extension.closed is True
            assert len(events) > 0
            assert events[-1] is None
