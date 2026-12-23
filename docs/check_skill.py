"""Run the Python helpers shipped in the Niquests skill against local services."""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import inspect
import json
import os
import re
import socket
import ssl
import threading
import zipfile
from base64 import b64encode
from collections import Counter
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import BaseRequestHandler, ThreadingTCPServer

import pytest
import trustme
from fastapi import FastAPI, Request, Response, WebSocket
from fastapi.responses import StreamingResponse
from jh2.config import H2Configuration
from jh2.connection import H2Connection
from jh2.events import RequestReceived

from niquests import AsyncSession, Session
from niquests.exceptions import HTTPError

SITE = Path(__file__).parent / "_build/zensical"


def load_examples():
    helpers = {}
    with zipfile.ZipFile(SITE / "niquests-skill.zip") as archive:
        for path in archive.namelist():
            if not path.endswith(".md"):
                continue
            for code in re.findall(r"^```python\n(.*?)^```$", archive.read(path).decode(), re.M | re.S):
                # Each block must carry its own imports.
                scope = {"__name__": path}
                exec(compile(code, path, "exec"), scope)
                for name, value in scope.items():
                    if (inspect.isfunction(value) or inspect.isclass(value)) and value.__module__ == path:
                        assert name not in helpers, (path, name)
                        helpers[name] = value
    return helpers


@contextmanager
def serve(server):
    with server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"127.0.0.1:{server.server_address[1]}"
        finally:
            server.shutdown()
            thread.join()


async def check_extensions(examples, origin):
    blocked = examples.pop("BlockedAddress")
    check = examples.pop("check_addresses")

    def numeric(address):
        return socket.getaddrinfo(address, 443, type=socket.SOCK_STREAM, flags=socket.AI_NUMERICHOST)

    # Numeric lookups exercise the OS record format without contacting these addresses.
    public = numeric("1.1.1.1") + numeric("2606:4700:4700::1111")
    assert check(public) is public
    for address in ("10.0.0.1", "100.64.0.1", "224.0.0.1", "::1", "::ffff:127.0.0.1", "fe80::1", "fc00::1"):
        with pytest.raises(blocked):
            check(public + numeric(address))

    prefix = origin + "/api/"
    with Session(resolver=examples.pop("NoPrivateIpResolver")(), timeout=3) as s:
        s.mount(prefix, examples["DigestAdapter"](resolver=s.resolver))
        with pytest.raises(blocked):
            s.get(prefix + "blocked")
    async with AsyncSession(resolver=examples.pop("AsyncNoPrivateIpResolver")(), timeout=3) as s:
        s.mount(prefix, examples["AsyncDigestAdapter"](resolver=s.resolver))
        with pytest.raises(blocked):
            await s.get(prefix + "blocked")

    url = prefix + "orders"
    supplied = "sha-512=:" + b64encode(hashlib.sha512(b"tea").digest()).decode() + ":"
    uploads = [
        (url, b"tea", {"Content-Digest": supplied}, [supplied]),
        (url, gzip.compress(b"tea"), {"Content-Encoding": "gzip"}, []),
        (origin + "/orders", b"tea", {}, []),
    ]

    def check_order(response, quantity):
        body, digests = response.json()
        assert json.loads(body) == {"item": "tea", "quantity": quantity}
        assert digests == ["sha-256=:" + b64encode(hashlib.sha256(body.encode()).digest()).decode() + ":"]

    async def upload():
        yield b"tea"

    with Session(timeout=3) as s:
        s.mount(prefix, examples.pop("DigestAdapter")(resolver=s.resolver))
        for quantity in (1, 2):
            check_order(s.post(url, json={"item": "tea", "quantity": quantity}), quantity)
        for target, data, headers, expected in uploads:
            assert s.post(target, data=data, headers=headers).json() == ["tea", expected]
        assert s.post(url, data=iter([b"tea"]), headers={"Content-Length": "3"}).json() == ["tea", []]
    async with AsyncSession(timeout=3) as s:
        s.mount(prefix, examples.pop("AsyncDigestAdapter")(resolver=s.resolver))
        for quantity in (1, 2):
            check_order(await s.post(url, json={"item": "tea", "quantity": quantity}), quantity)
        for target, data, headers, expected in uploads:
            assert (await s.post(target, data=data, headers=headers)).json() == ["tea", expected]
        assert (await s.post(url, data=upload(), headers={"Content-Length": "3"})).json() == ["tea", []]

    url = "asset://app/banner.txt"
    with Session() as s:
        s.mount("asset://", examples.pop("AssetAdapter")({url: b"Welcome"}))
        assert s.get(url).text == "Welcome"
        assert s.get("asset://app/missing.txt").status_code == 404
        assert s.post(url).status_code == 405
        with s.get(url, stream=True) as response:
            assert next(response.iter_content(3)) == b"Wel"
        assert response.raw.closed


async def check_http1(examples):
    hits = Counter()

    class API(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def do_GET(self):
            hits[self.path] += 1
            self.reply(self.path)

        def do_POST(self):
            payload = self.rfile.read(int(self.headers["Content-Length"]))
            if self.headers.get("Content-Encoding") == "gzip":
                payload = gzip.decompress(payload)
            self.reply([payload.decode(), self.headers.get_all("Content-Digest", [])])

        def reply(self, value):
            body = json.dumps(value).encode()
            self.send_response(503 if self.path == "/busy" else 200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with serve(ThreadingHTTPServer(("127.0.0.1", 0), API)) as address:
        origin = "http://" + address
        await check_extensions(examples, origin)
        assert hits["/api/blocked"] == 0
        assert examples.pop("list_projects")(origin + "/v1") == "/v1/projects?limit=50"
        with examples.pop("read_client")(origin) as session:
            assert session.get("/busy").status_code == 503
            assert hits["/busy"] == 3
        ready = []
        examples["consume_ready"](origin, ["/a", "/a", "/b"], lambda i, v: ready.append((i, v)), window=2)
        assert ready == [(0, "/a"), (1, "/a"), (2, "/b")]


async def check_http2(examples):
    # Both requests must reach the same connection. The client must use the
    # summary before the server will send the report, regardless of timings.
    consumed = threading.Event()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ca = trustme.CA()
    ca.issue_cert("127.0.0.1").configure_cert(context)
    context.set_alpn_protocols(["h2"])

    class Peer(BaseRequestHandler):
        def handle(self):
            self.request.settimeout(10)
            with context.wrap_socket(self.request, server_side=True) as peer:
                h2 = H2Connection(config=H2Configuration(client_side=False, header_encoding="utf-8"))
                h2.initiate_connection()
                peer.sendall(h2.data_to_send())

                def reply(stream_id, path):
                    h2.send_headers(stream_id, [(":status", "200"), ("content-type", "application/json")])
                    h2.send_data(stream_id, json.dumps(path).encode(), end_stream=True)
                    peer.sendall(h2.data_to_send())

                report = None
                while True:
                    data = peer.recv(65536)
                    if not data:
                        return
                    for event in h2.receive_data(data):
                        if not isinstance(event, RequestReceived):
                            continue
                        path = dict(event.headers)[":path"]
                        if path == "/report":
                            report = event.stream_id
                            continue
                        reply(event.stream_id, path)
                        if path == "/summary":
                            assert report is not None and consumed.wait(5)
                            reply(report, "/report")
                    peer.sendall(h2.data_to_send())

    def show(value):
        assert value == "/summary"
        consumed.set()

    with ca.cert_pem.tempfile() as bundle, serve(ThreadingTCPServer(("127.0.0.1", 0), Peer)) as address:
        origin = "https://" + address
        os.environ["REQUESTS_CA_BUNDLE"] = bundle
        assert examples.pop("load_dashboard")(origin, show) == "/report"
        consumed.clear()
        assert await examples.pop("load_dashboard_async")(origin, show) == "/report"
        consumed.clear()
        order = []

        def emit(index, value):
            if index == 1:
                show(value)
            order.append((index, value))

        examples.pop("consume_ready")(origin, ["/report", "/summary"], emit, window=2)
        assert order == [(1, "/summary"), (0, "/report")]
        profiles = await examples.pop("compare_profiles")(origin + "/test", verify=bundle)
        assert profiles == {"rtls": (200, 20), "utls": (200, 20)}


async def check_app(examples):
    app = FastAPI()
    seen = []
    data = b"abc" * 30000
    stopped = asyncio.Event()

    @app.get("/projects")
    async def projects(q: str, request: Request):
        seen.append((q, request.headers["authorization"], request.cookies))
        if q == "redirect":
            return Response(status_code=302, headers={"location": "/unexpected"})
        return Response(b"[]", media_type="application/json", headers={"set-cookie": "user=first; Path=/"})

    @app.get("/file")
    async def file():
        return Response(data)

    @app.get("/live")
    async def live():
        async def chunks():
            try:
                yield data
                await asyncio.Event().wait()
            finally:
                stopped.set()

        return StreamingResponse(chunks())

    @app.get("/events")
    async def events():
        return Response("data: line 1\ndata: line 2\n\n", media_type="text/event-stream")

    @app.websocket("/echo")
    async def echo(ws: WebSocket):
        await ws.accept()
        await ws.send_text(await ws.receive_text())
        await ws.close()

    @app.get("/{item}")
    async def read(item: str):
        assert item != "unexpected"
        return item

    async with AsyncSession(app=app, allow_incoming_cookies=False) as session:
        search = examples.pop("search_projects")
        assert await search(session, "a & b", "Demo one") == []
        with pytest.raises(HTTPError) as redirect:
            await search(session, "redirect", "Demo two")
        assert redirect.value.response.status_code == 302
        assert seen == [("a & b", "Demo one", {}), ("redirect", "Demo two", {})]
        assert "Authorization" not in session.headers
        assert await examples.pop("get_pair")(session) == ("left", "right")
        assert await examples.pop("get_success_json")(session, "/item") == "item"

        output = bytearray()

        async def write(chunk):
            output.extend(chunk)

        copy = examples.pop("copy_body")
        with pytest.raises(ValueError, match="exceeds"):
            await copy(session, "/file", write, limit=1024)
        assert len(output) <= 1024
        output.clear()
        assert await copy(session, "/file", write, limit=len(data)) == len(data)
        assert output == data
        output.clear()
        await examples.pop("stream_to")(session, "/file", write)
        assert output == data

        writing = asyncio.Event()

        async def blocked_write(chunk):
            writing.set()
            await asyncio.Event().wait()

        async with asyncio.timeout(5):
            transfer = asyncio.create_task(copy(session, "/live", blocked_write, limit=len(data)))
            await writing.wait()
            transfer.cancel()
            with pytest.raises(asyncio.CancelledError):
                await transfer
            await stopped.wait()
        assert (await session.get("/after")).json() == "after"

        received = []

        async def handle(event):
            received.append(event.data)

        await examples.pop("read_events")(session, "sse://default/events", handle)
        assert received == ["line 1\nline 2"]
        assert await examples.pop("exchange")(session, "wss://default/echo", "hello") == "hello"

        await check_workers(examples.pop("consume_json"), session)


async def check_workers(consume, session):
    results = {}
    active = 0
    full = asyncio.Event()

    def paths():
        for i in range(25):
            assert i - len(results) < 3, "Input consumed ahead of the worker limit"
            yield f"/{i}"

    async def emit(index, value):
        nonlocal active
        active += 1
        if active == 3:
            full.set()
        await full.wait()
        results[index] = value
        active -= 1

    async with asyncio.timeout(5):
        await consume(session, paths(), emit, workers=3)
    assert results == {i: str(i) for i in range(25)}


async def main():
    os.environ["NO_PROXY"] = "127.0.0.1"
    examples = load_examples()
    count = len(examples)
    examples.pop("check_wsgi_cookie")()
    await examples.pop("check_round_trip")()
    await check_app(examples)
    await check_http1(examples)
    await check_http2(examples)
    assert not examples, f"Missing checks for {list(examples)}"
    print(f"Checked {count} packaged skill functions and classes with WSGI, ASGI, HTTP/1.1 and HTTP/2")


if __name__ == "__main__":
    asyncio.run(main())
