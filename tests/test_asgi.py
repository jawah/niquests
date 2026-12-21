from __future__ import annotations

import asyncio
import json
import typing

import pytest
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import JSONResponse
from niquests.packages.urllib3.contrib.webextensions.sse import ServerSentEvent
from niquests.packages.urllib3.exceptions import MaxRetryError
from starlette.responses import RedirectResponse, StreamingResponse

from niquests import AsyncSession, ConnectTimeout, ReadTimeout, RetryConfiguration, Session, TimeoutConfiguration
from niquests.exceptions import ConnectionError as RequestsConnectionError

app = FastAPI()


@app.get("/hello")
async def hello(request: Request):
    return {
        "method": request.method,
        "path": request.url.path,
        "query": str(request.query_params),
        "param": str(request.path_params),
        "message": "hello from asgi",
    }


@app.get("/retries")
async def retries(request: Request):
    # Use a simple counter stored in app state
    if not hasattr(app.state, "_retry_count"):
        app.state._retry_count = 0

    app.state._retry_count += 1

    if app.state._retry_count == 1:
        return JSONResponse({"message": "temporary failure"}, status_code=503)

    # Reset for next test
    count = app.state._retry_count
    app.state._retry_count = 0
    return {"message": "success", "attempts": count}


@app.websocket("/ws-echo")
async def ws_echo(websocket: WebSocket):
    await websocket.accept()
    while True:
        try:
            data = await websocket.receive()
        except Exception:
            break
        if data["type"] == "websocket.disconnect":
            break
        if "text" in data:
            await websocket.send_text(f"echo: {data['text']}")
        elif "bytes" in data:
            await websocket.send_bytes(data["bytes"])


@app.websocket("/ws-close")
async def ws_close(websocket: WebSocket):
    await websocket.accept()
    await websocket.send_text("bye")
    await websocket.close()


@app.get("/sse-events")
async def sse_events():
    async def generate():
        for i in range(3):
            yield f"event: message\ndata: event {i}\nid: {i}\n\n"
        yield ": heartbeat\r\n\r\n"
        yield "retry: 1500\r\ndata: first\r\nda"
        yield "ta:\r\ndata:  last\r\n\r\n"
        yield "event: done\nid: bad\x00id\nretry: invalid\nunknown: ignored\ndata: finished\n\n"
        yield b"data: caf\xc3"
        yield b""
        yield b"\xa9\r\n\r\nid:\ndata: reset\n\ndata: last\r\r"

    return StreamingResponse(generate(), media_type="text/event-stream")


@app.api_route("/echo", methods=["GET", "POST", "PUT", "DELETE"])
async def echo(request: Request):
    body = await request.json() if request.headers.get("content-type") == "application/json" else await request.body()

    return {
        "method": request.method,
        "path": request.url.path,
        "query": str(request.query_params),
        "param": str(request.path_params),
        "body": body,
        "headers": dict(request.headers),
    }


@app.get("/cookies")
async def cookies(request: Request):
    return request.cookies


@app.post("/cookies")
async def set_cookies():
    resp = JSONResponse({"ok": True})
    resp.set_cookie("flavor", "lime")
    resp.set_cookie("color", "green")
    return resp


@app.get("/redirect-me")
async def redirect_me():
    return RedirectResponse(url="/path/to/home", status_code=302)


@app.get("/path/to/home")
async def home():
    return {"message": "home"}


@pytest.mark.asyncio
@pytest.mark.parametrize("timeout", ((1, 2), (1, 2, 3), TimeoutConfiguration(total=3)))
async def test_asgi_basic(timeout):
    async with AsyncSession(app=app) as s:
        assert "ASGIAdapter Native" in repr(s)
        resp = await s.get("/hello", params={"foo": "bar", "channels": [0, 3]}, timeout=timeout)
        assert resp.status_code == 200
        assert resp.json()["path"] == "/hello"
        assert resp.json()["query"] == "foo=bar&channels=0&channels=3"


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", (True, False))
async def test_asgi_cookies(stream):
    cookies = {"flavor": "lime", "color": "green"}
    async with AsyncSession(app=app) as s:
        resp = await s.post("/cookies", stream=stream)
        assert resp.cookies.get_dict() == cookies
        if stream:
            body = b"".join([chunk async for chunk in await resp.iter_content(8)])
            assert json.loads(body) == {"ok": True}
        assert s.cookies.get_dict() == cookies
        assert (await s.get("/cookies")).json() == cookies


@pytest.mark.asyncio
async def test_asgi_retries():
    # Reset counter for test isolation
    app.state._retry_count = 0

    async with AsyncSession(app=app, retries=RetryConfiguration(total=1, status_forcelist=(503,))) as s:
        resp = await s.get("/retries")
        assert resp.status_code == 200

        resp = await s.get("/retries")
        assert resp.status_code == 200

    async with AsyncSession(app=app) as s:
        resp = await s.get("/retries")
        assert resp.status_code == 503


@pytest.mark.asyncio
@pytest.mark.parametrize("raise_on_status", (True, False))
async def test_asgi_retry_exhaustion(raise_on_status):
    attempts = 0

    async def unavailable(scope, receive, send):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("temporary failure")
        await send({"type": "http.response.start", "status": 503})
        await send({"type": "http.response.body", "body": b"unavailable"})

    retries = RetryConfiguration(total=2, status_forcelist=(503,), raise_on_status=raise_on_status)
    async with AsyncSession(app=unavailable, retries=retries) as s:
        if raise_on_status:
            with pytest.raises(MaxRetryError, match="503"):
                await s.get("/")
        else:
            resp = await s.get("/")
            assert resp.status_code == 503
            assert resp.content == b"unavailable"
        assert attempts == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("data", ("café", bytearray("café", "utf-8")))
async def test_asgi_text_upload(data):
    async with AsyncSession(app=app) as s:
        payload = (await s.post("/echo", data=data)).json()
        assert payload["body"] == "café"
        assert payload["headers"]["content-length"] == "5"


@pytest.mark.asyncio
@pytest.mark.parametrize("chunks", [(b"foo", b"", b"bar"), ("foo", "", "bar")])
async def test_asgi_iterable_upload(chunks):
    async with AsyncSession(app=app) as s:
        resp = await s.post("/echo", data=iter(chunks))
        assert resp.json()["body"] == "foobar"


@pytest.mark.asyncio
@pytest.mark.parametrize("chunks", [(b"foo", b"", b"bar"), ("foo", "", "bar")])
async def test_asgi_aiter(chunks):
    async def generate() -> typing.AsyncIterator[bytes | str]:
        for _ in range(32):
            for chunk in chunks:
                yield chunk
            await asyncio.sleep(0)

    async with AsyncSession(app=app) as s:
        resp = await s.post("/echo", data=generate())
        assert resp.status_code == 200
        assert resp.json()["path"] == "/echo"
        assert resp.json()["body"] == "foobar" * 32


@pytest.mark.asyncio
async def test_asgi_stream_response():
    async with AsyncSession(app=app) as s:
        resp = await s.post(
            "/echo",
            data="foobar" * 32,
            stream=True,
        )
        assert resp.status_code == 200

        body = b""

        async for chunk in await resp.iter_content(6):
            body += chunk

        payload = json.loads(body)

        assert payload["path"] == "/echo"
        assert payload["body"] == "foobar" * 32


@pytest.mark.asyncio
async def test_asgi_raw_stream():
    async def generate():
        yield b"one"
        yield b""
        yield b"two"
        yield b"three"

    async def stream(scope, receive, send):
        await StreamingResponse(generate())(scope, receive, send)

    async with AsyncSession(app=stream) as s:
        resp = await s.get("/", stream=True)
        assert [chunk async for chunk in resp.raw.stream(4)] == [b"onet", b"woth", b"ree"]
        assert await resp.raw.read() == b""

        resp = await s.get("/", stream=True)
        assert [chunk async for chunk in resp.raw] == [b"one", b"two", b"three"]

        resp = await s.get("/", stream=True)
        assert await resp.raw.read(0) == b""
        assert await resp.raw.__anext__() == b"onetwothree"
        with pytest.raises(StopAsyncIteration):
            await resp.raw.__anext__()


@pytest.mark.asyncio
@pytest.mark.parametrize("chunks", [(b"hello",), (b"hello", b" world")])
async def test_asgi_raw_iteration_after_read(chunks):
    async def stream(scope, receive, send):
        await send({"type": "http.response.start", "status": 200})
        for i, chunk in enumerate(chunks):
            await send({"type": "http.response.body", "body": chunk, "more_body": i + 1 < len(chunks)})

    async with AsyncSession(app=stream) as s:
        resp = await s.get("/", stream=True)
        assert await resp.raw.read(2) == b"he"
        assert [chunk async for chunk in resp.raw] == [b"llo", *chunks[1:]]
        assert await resp.raw.read() == b""


@pytest.mark.asyncio
async def test_asgi_stream_error_before_headers():
    async def failing_app(scope, receive, send):
        raise RuntimeError("application failed")

    async with AsyncSession(app=failing_app, retries=False) as s:
        with pytest.raises(RequestsConnectionError, match="before sending response headers") as exc:
            await s.get("/", stream=True)
        assert isinstance(exc.value.__cause__, RuntimeError)
        assert str(exc.value.__cause__) == "application failed"


@pytest.mark.asyncio
@pytest.mark.parametrize("fail", (True, False))
async def test_asgi_interrupted_stream(fail):
    failure = RuntimeError("application failed")

    async def interrupted(scope, receive, send):
        await send({"type": "http.response.start", "status": 200})
        await send({"type": "http.response.body", "body": b"first", "more_body": True})
        if fail:
            raise failure

    async with AsyncSession(app=interrupted) as s:
        resp = await s.get("/", stream=True)
        chunks = await resp.iter_content(5)
        assert await chunks.__anext__() == b"first"
        with pytest.raises(RequestsConnectionError, match="response body") as exc:
            await chunks.__anext__()
        assert exc.value.__cause__ is (failure if fail else None)


@pytest.mark.asyncio
@pytest.mark.parametrize("chunk_size", (None, 2))
async def test_asgi_final_body_before_background_work(chunk_size):
    release = asyncio.Event()
    finished = asyncio.Event()

    async def background(scope, receive, send):
        await send({"type": "http.response.start", "status": 200})
        await send({"type": "http.response.body", "body": b"hello", "more_body": False})
        await release.wait()
        finished.set()

    async with AsyncSession(app=background) as s:
        resp = await s.get("/", stream=True, timeout=0.2)
        try:
            if chunk_size is None:
                assert await resp.content == b"hello"
            else:
                assert [chunk async for chunk in await resp.iter_content(chunk_size)] == [b"he", b"ll", b"o"]
            await resp.close()
            assert not finished.is_set()
        finally:
            release.set()
        await asyncio.wait_for(finished.wait(), timeout=5)


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", (True, False))
async def test_asgi_missing_status(stream):
    stopped = asyncio.Event()

    async def invalid_response(scope, receive, send):
        try:
            await send({"type": "http.response.start"})
            await asyncio.Event().wait()
        finally:
            stopped.set()

    async with AsyncSession(app=invalid_response, retries=False) as s:
        with pytest.raises(KeyError, match="status"):
            await asyncio.wait_for(s.get("/", stream=stream), timeout=5)
        assert stopped.is_set()


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", (True, False))
async def test_asgi_request_timeout(stream):
    stopped = asyncio.Event()

    async def stall(scope, receive, send):
        try:
            if not stream:
                await send({"type": "http.response.start", "status": 200})
            await asyncio.Event().wait()
        finally:
            stopped.set()

    async with AsyncSession(app=stall, retries=False) as s:
        with pytest.raises(ConnectTimeout if stream else ReadTimeout):
            await asyncio.wait_for(s.get("/", stream=stream, timeout=0.1), timeout=5)
        assert stopped.is_set()


@pytest.mark.asyncio
@pytest.mark.parametrize("amount", (None, 1))
async def test_asgi_stream_read_timeout(amount):
    stopped = asyncio.Event()

    async def generate():
        try:
            yield b"first"
            await asyncio.Event().wait()
        finally:
            stopped.set()

    async with AsyncSession(app=StreamingResponse(generate())) as s:
        resp = await s.get("/", stream=True, timeout=0.1)
        assert await resp.raw.read(5) == b"first"
        with pytest.raises(ReadTimeout):
            await asyncio.wait_for(resp.raw.read(amount), timeout=5)
        assert stopped.is_set()
        await resp.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("url, stream", [("/", True), ("/", False), ("ws://default/", False), ("sse://default/", False)])
async def test_asgi_cancel_request(url, stream):
    started = asyncio.Event()
    stopped = asyncio.Event()

    async def stall(scope, receive, send):
        if scope["path"] == "/hello":
            await app(scope, receive, send)
            return
        try:
            started.set()
            await asyncio.Event().wait()
        finally:
            stopped.set()

    async with AsyncSession(app=stall) as s:
        task = asyncio.create_task(s.get(url, stream=stream))
        await asyncio.wait_for(started.wait(), timeout=5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert stopped.is_set()
        assert (await s.get("/hello")).status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize("amount", (None, 1))
async def test_asgi_cancel_read(amount):
    stopped = asyncio.Event()

    async def generate():
        try:
            yield b"first"
            await asyncio.Event().wait()
        finally:
            stopped.set()

    async with AsyncSession(app=StreamingResponse(generate())) as s:
        resp = await s.get("/", stream=True)
        assert await resp.raw.read(5) == b"first"
        task = asyncio.create_task(resp.raw.read(amount))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert stopped.is_set()
        await resp.close()


@pytest.mark.asyncio
async def test_asgi_close_unread_stream():
    closed = asyncio.Event()

    async def generate():
        try:
            yield b"first"
            await asyncio.Event().wait()
        finally:
            closed.set()

    async with AsyncSession(app=StreamingResponse(generate())) as s:
        resp = await s.get("/", stream=True)
        assert not closed.is_set()
        await asyncio.wait_for(resp.close(), timeout=5)
        assert closed.is_set()
        await resp.close()


@pytest.mark.parametrize("timeout", ((1, 2), (1, 2, 3), TimeoutConfiguration(total=3)))
def test_thread_asgi_basic(timeout):
    with Session(app=app) as s:
        assert "ASGIAdapter Thread" in repr(s)
        resp = s.get("/hello", params={"foo": "bar", "channels": [0, 3]}, timeout=timeout)
        assert resp.status_code == 200
        assert resp.json()["path"] == "/hello"
        assert resp.json()["query"] == "foo=bar&channels=0&channels=3"


@pytest.mark.parametrize("allow_incoming_cookies", (True, False))
def test_thread_asgi_cookies(allow_incoming_cookies):
    cookies = {"flavor": "lime", "color": "green"}
    expected = cookies if allow_incoming_cookies else {}
    with Session(app=app, allow_incoming_cookies=allow_incoming_cookies) as s:
        resp = s.post("/cookies")
        assert resp.cookies.get_dict() == cookies
        assert s.get("/cookies").json() == expected
        assert s.cookies.get_dict() == expected


def test_thread_asgi_retries():
    # Reset counter for test isolation
    app.state._retry_count = 0

    with Session(app=app, retries=RetryConfiguration(total=1, status_forcelist=(503,))) as s:
        resp = s.get("/retries")
        assert resp.status_code == 200

        resp = s.get("/retries")
        assert resp.status_code == 200

    with Session(app=app) as s:
        resp = s.get("/retries")
        assert resp.status_code == 503


def test_thread_asgi_iterable_upload():
    with Session(app=app) as s:
        resp = s.post("/echo", data=iter(("caf", "", "é")))
        assert resp.json()["body"] == "café"


def test_thread_asgi_app_error():
    async def failing_app(scope, receive, send):
        if scope["type"] == "http":
            raise RuntimeError("application failed")

    with Session(app=failing_app, retries=False) as s:
        with pytest.raises(RuntimeError, match="application failed"):
            s.get("/")


def test_thread_asgi_stream_response():
    with Session(app=app) as s:
        with pytest.raises(ValueError):
            s.post(
                "/echo",
                data=b"foobar" * 32,
                stream=True,
            )


@pytest.mark.asyncio
@pytest.mark.parametrize("fail", (True, False))
async def test_asgi_websocket_exit_before_accept(fail):
    async def disconnect(scope, receive, send):
        await receive()
        if fail:
            raise RuntimeError("handshake failed")

    async with AsyncSession(app=disconnect, retries=False) as s:
        with pytest.raises(ConnectionError, match="before accepting") as exc:
            await asyncio.wait_for(s.get("ws://default/"), timeout=2)
        if fail:
            assert isinstance(exc.value.__cause__, RuntimeError)
        else:
            assert exc.value.__cause__ is None


@pytest.fixture
def stalled_handshake():
    stopped = []

    async def stall(scope, receive, send):
        if scope["type"] == "lifespan":
            return
        try:
            await receive()
            await asyncio.sleep(2)
            if scope["type"] == "websocket":
                await send({"type": "websocket.accept"})
            else:
                await send({"type": "http.response.start", "status": 200})
        finally:
            stopped.append(scope["type"])

    return stall, stopped


@pytest.mark.asyncio
async def test_asgi_websocket_exit_after_accept():
    async def disconnect(scope, receive, send):
        await receive()
        await send({"type": "websocket.accept"})
        raise RuntimeError("handler failed")

    async with AsyncSession(app=disconnect) as s:
        resp = await s.get("ws://default/")
        with pytest.raises(ConnectionError, match="without closing") as exc:
            await asyncio.wait_for(resp.extension.next_payload(), timeout=2)
        assert isinstance(exc.value.__cause__, RuntimeError)
        assert resp.extension.closed


@pytest.mark.asyncio
@pytest.mark.parametrize("scheme", ("ws", "sse"))
async def test_asgi_handshake_timeout(scheme, stalled_handshake):
    stall, stopped = stalled_handshake
    async with AsyncSession(app=stall, retries=False) as s:
        with pytest.raises(ConnectTimeout):
            await s.get(f"{scheme}://default/", timeout=0.1)
        assert stopped == ["websocket" if scheme == "ws" else "http"]


@pytest.mark.parametrize("scheme", ("ws", "sse"))
def test_thread_asgi_handshake_timeout(scheme, stalled_handshake):
    stall, stopped = stalled_handshake
    with Session(app=stall, retries=False) as s:
        with pytest.raises(ConnectTimeout):
            s.get(f"{scheme}://default/", timeout=(0.1, 5))
        assert stopped == ["websocket" if scheme == "ws" else "http"]


@pytest.mark.asyncio
async def test_asgi_websocket_rejected():
    async with AsyncSession(app=app, retries=False) as s:
        with pytest.raises(ConnectionError, match="WebSocket connection rejected"):
            await s.get("ws://default/missing")


@pytest.mark.asyncio
async def test_asgi_websocket_message_before_accept():
    stopped = asyncio.Event()

    async def premature_message(scope, receive, send):
        await receive()
        try:
            await send({"type": "websocket.send", "text": "too early"})
            await asyncio.Event().wait()
        finally:
            stopped.set()

    async with AsyncSession(app=premature_message, retries=False) as s:
        with pytest.raises(ConnectionError, match="websocket.send"):
            await asyncio.wait_for(s.get("ws://default/"), timeout=5)
        assert stopped.is_set()


@pytest.mark.asyncio
async def test_asgi_websocket_server_close():
    async with AsyncSession(app=app) as s:
        resp = await s.get("ws://default/ws-close")
        ext = resp.extension
        assert await ext.next_payload() == "bye"
        assert await ext.next_payload() is None
        assert ext.closed
        await ext.close()
        with pytest.raises(OSError, match="closed"):
            await ext.next_payload()
        with pytest.raises(OSError, match="closed"):
            await ext.send_payload("late")


@pytest.mark.asyncio
async def test_asgi_websocket_text():
    async with AsyncSession(app=app) as s:
        resp = await s.get("wss://default/ws-echo")
        assert resp.status_code == 101

        ext = resp.extension
        assert ext is not None
        assert ext.closed is False

        await ext.send_payload("hello")
        msg = await ext.next_payload()
        assert msg == "echo: hello"

        await ext.send_payload("world")
        msg = await ext.next_payload()
        assert msg == "echo: world"

        await ext.close()
        assert ext.closed is True


@pytest.mark.asyncio
async def test_asgi_websocket_binary():
    async with AsyncSession(app=app) as s:
        resp = await s.get("wss://default/ws-echo")
        ext = resp.extension

        await ext.send_payload(b"\x00\x01\x02")
        msg = await ext.next_payload()
        assert msg == b"\x00\x01\x02"

        await ext.close()


@pytest.mark.asyncio
async def test_asgi_sse():
    async with AsyncSession(app=app) as s:
        resp = await s.get("sse://default/sse-events")
        assert resp.status_code == 200

        ext = resp.extension
        assert ext is not None
        assert ext.closed is False

        events = []
        while True:
            event = await ext.next_payload()
            if event is None:
                break
            assert isinstance(event, ServerSentEvent)
            events.append(event)

        assert len(events) == 8
        assert events[0].data == "event 0"
        assert events[0].event == "message"
        assert events[0].id == "0"
        assert events[3].data == "first\n\n last"
        assert events[3].retry == 1500
        assert events[4].event == "done"
        assert events[4].data == "finished"
        assert events[4].id == "2"
        assert events[4].retry is None
        assert [(e.data, e.id) for e in events[5:]] == [("café", "2"), ("reset", ""), ("last", "")]
        assert ext.closed is True


@pytest.mark.asyncio
@pytest.mark.parametrize("close", (True, False))
async def test_asgi_sse_final_body(close):
    release = asyncio.Event()
    finished = asyncio.Event()

    async def events(scope, receive, send):
        message = await receive()
        await send({"type": "http.response.start", "status": 200})
        data = scope["scheme"].encode() + b" " + message["body"]
        await send({"type": "http.response.body", "body": b"data: " + data + b"\n\n"})
        await release.wait()
        finished.set()

    async with AsyncSession(app=events) as s:
        resp = await s.post("psse://default/events", data="done")
        try:
            assert (await resp.extension.next_payload()).data == "http done"
            if close:
                await resp.extension.close()
            else:
                assert await asyncio.wait_for(resp.extension.next_payload(), timeout=2) is None
            assert resp.extension.closed
        finally:
            release.set()
        await asyncio.wait_for(finished.wait(), timeout=2)


@pytest.mark.asyncio
async def test_asgi_sse_closed_before_headers():
    async def disconnect(scope, receive, send):
        return

    async with AsyncSession(app=disconnect, retries=0) as s:
        with pytest.raises(MaxRetryError) as exc_info:
            await s.get("sse://default/events")
        assert isinstance(exc_info.value.reason, ConnectionError)
        assert "before sending response headers" in str(exc_info.value.reason)


@pytest.mark.asyncio
@pytest.mark.parametrize("started, fail", [(False, True), (True, True), (True, False)])
async def test_asgi_sse_app_error(started, fail):
    failure = RuntimeError("event producer failed") if fail else None

    async def events(scope, receive, send):
        if started:
            await send({"type": "http.response.start", "status": 200})
            await send({"type": "http.response.body", "body": b"data: first\n\n", "more_body": True})
        if failure is not None:
            raise failure

    async with AsyncSession(app=events, retries=False) as s:
        if started:
            resp = await s.get("sse://default/events")
            assert (await resp.extension.next_payload()).data == "first"
            with pytest.raises(ConnectionError) as exc:
                await resp.extension.next_payload()
            assert resp.extension.closed
        else:
            with pytest.raises(ConnectionError) as exc:
                await s.get("sse://default/events")
        assert exc.value.__cause__ is failure


@pytest.mark.asyncio
async def test_asgi_sse_close():
    async with AsyncSession(app=app) as s:
        resp = await s.get("sse://default/sse-events")
        ext = resp.extension

        assert await ext.next_payload(raw=True) == "event: message\ndata: event 0\nid: 0\n\n"
        await ext.close()
        assert ext.closed is True
        await ext.close()
        with pytest.raises(OSError, match="closed"):
            await ext.next_payload()


@pytest.mark.asyncio
async def test_asgi_sse_send_forbidden():
    async with AsyncSession(app=app) as s:
        resp = await s.get("sse://default/sse-events")
        ext = resp.extension

        with pytest.raises(NotImplementedError):
            await ext.send_payload("nope")

        await ext.close()


def test_thread_asgi_websocket_rejected():
    with Session(app=app) as s:
        with pytest.raises(ConnectionError, match="WebSocket connection rejected"):
            s.get("ws://default/missing")


def test_thread_asgi_websocket_server_close():
    with Session(app=app) as s:
        resp = s.get("ws://default/ws-close")
        ext = resp.extension
        assert ext.next_payload() == "bye"
        assert ext.next_payload() is None
        assert ext.closed
        ext.close()
        with pytest.raises(OSError, match="closed"):
            ext.next_payload()
        with pytest.raises(OSError, match="closed"):
            ext.send_payload("late")


def test_thread_asgi_websocket_text():
    with Session(app=app) as s:
        resp = s.get("wss://default/ws-echo")
        assert resp.status_code == 101

        ext = resp.extension
        assert ext is not None
        assert ext.closed is False

        ext.send_payload("hello")
        msg = ext.next_payload()
        assert msg == "echo: hello"

        ext.send_payload("world")
        msg = ext.next_payload()
        assert msg == "echo: world"

        ext.close()
        assert ext.closed is True


def test_thread_asgi_websocket_binary():
    with Session(app=app) as s:
        resp = s.get("wss://default/ws-echo")
        ext = resp.extension

        ext.send_payload(b"\x00\x01\x02")
        msg = ext.next_payload()
        assert msg == b"\x00\x01\x02"

        ext.close()


def test_thread_asgi_sse():
    with Session(app=app) as s:
        resp = s.get("sse://default/sse-events")
        assert resp.status_code == 200

        ext = resp.extension
        assert ext is not None
        assert ext.closed is False

        events = []
        while True:
            event = ext.next_payload()
            if event is None:
                break
            assert isinstance(event, ServerSentEvent)
            events.append(event)

        assert len(events) == 8
        assert events[0].data == "event 0"
        assert events[0].event == "message"
        assert events[0].id == "0"
        assert events[3].data == "first\n\n last"
        assert events[3].retry == 1500
        assert events[4].event == "done"
        assert events[4].data == "finished"
        assert events[4].id == "2"
        assert events[4].retry is None
        assert [(e.data, e.id) for e in events[5:]] == [("café", "2"), ("reset", ""), ("last", "")]
        assert ext.closed is True


@pytest.mark.parametrize("reject_lifespan", (False, True))
def test_thread_asgi_sse_function(reject_lifespan):
    async def events(scope, receive, send):
        if scope["type"] == "lifespan":
            if reject_lifespan:
                raise NotImplementedError
            return
        await send({"type": "http.response.start", "status": 200})
        await send({"type": "http.response.body", "body": b"data: done\n\n"})

    with Session(app=events) as s:
        resp = s.get("sse://default/events")
        assert resp.extension.next_payload().data == "done"
        assert resp.extension.next_payload() is None


def test_thread_asgi_lifespan_startup_failed():
    loops = []

    async def failing_app(scope, receive, send):
        loops.append(asyncio.get_running_loop())
        assert (await receive())["type"] == "lifespan.startup"
        await send({"type": "lifespan.startup.failed", "message": "startup failed"})

    with Session(app=failing_app) as s:
        with pytest.raises(RuntimeError, match="startup failed"):
            s.get("/")
    assert loops[0].is_closed()


@pytest.mark.parametrize("shutdown", ("complete", "failed"))
def test_thread_asgi_lifespan_shutdown(shutdown):
    events = []
    loops = []

    async def lifespan_app(scope, receive, send):
        if scope["type"] == "lifespan":
            events.append((await receive())["type"])
            await send({"type": "lifespan.startup.complete"})
            events.append((await receive())["type"])
            await send({"type": f"lifespan.shutdown.{shutdown}"})
            return
        loops.append(asyncio.get_running_loop())
        await app(scope, receive, send)

    with Session(app=lifespan_app) as s:
        assert s.get("/hello").status_code == 200
        assert s.get("/hello").status_code == 200
        assert loops[0] is loops[1]
        assert loops[0].is_running()
    s.close()
    assert events == ["lifespan.startup", "lifespan.shutdown"]
    assert loops[0].is_closed()

    with s:
        assert s.get("/hello").status_code == 200
        assert loops[2] is not loops[0]
    assert loops[2].is_closed()


def test_thread_asgi_close_pending_websocket():
    stopped = []

    async def websocket(scope, receive, send):
        if scope["type"] == "lifespan":
            return
        assert (await receive())["type"] == "websocket.connect"
        await send({"type": "websocket.accept"})
        try:
            await receive()
        finally:
            stopped.append(asyncio.get_running_loop())

    with Session(app=websocket) as s:
        assert s.get("ws://default/").status_code == 101
        assert not stopped
    assert len(stopped) == 1
    assert stopped[0].is_closed()


def test_thread_asgi_sse_close():
    with Session(app=app) as s:
        resp = s.get("sse://default/sse-events")
        ext = resp.extension

        assert ext.next_payload(raw=True) == "event: message\ndata: event 0\nid: 0\n\n"
        ext.close()
        assert ext.closed is True
        ext.close()
        with pytest.raises(OSError, match="closed"):
            ext.next_payload()


def test_thread_asgi_sse_closed_before_headers():
    async def disconnect(scope, receive, send):
        return

    with Session(app=disconnect) as s:
        with pytest.raises(ConnectionError, match="before sending response headers"):
            s.get("sse://default/events")


@pytest.mark.parametrize("scheme", ("sse", "ws"))
def test_thread_asgi_close_propagates_app_error(scheme):
    async def events(scope, receive, send):
        if scope["type"] == "websocket":
            await receive()
            await send({"type": "websocket.accept"})
        else:
            await send({"type": "http.response.start", "status": 200})
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            raise RuntimeError("stream cleanup failed")

    local_app = FastAPI()
    local_app.mount("/events", events)
    with Session(app=local_app) as s:
        resp = s.get(f"{scheme}://default/events/")
        with pytest.raises(RuntimeError, match="stream cleanup failed"):
            resp.extension.close()


def test_thread_asgi_sse_send_forbidden():
    with Session(app=app) as s:
        resp = s.get("sse://default/sse-events")
        ext = resp.extension

        with pytest.raises(NotImplementedError):
            ext.send_payload("nope")

        ext.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", (True, False))
async def test_asgi_relative_redirect_not_followed(stream):
    # Regression for jawah/niquests#406: a relative Location with an asgi://
    # base url used to raise MissingSchema even when allow_redirects=False.
    async with AsyncSession(app=app) as s:
        resp = await s.get("/redirect-me", allow_redirects=False, stream=stream)
        assert resp.status_code == 302
        assert resp.headers.get("location") == "/path/to/home"
        assert resp.next.url == "asgi://default/path/to/home"


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", (True, False))
async def test_asgi_relative_redirect_followed(stream):
    async with AsyncSession(app=app) as s:
        resp = await s.get("/redirect-me", allow_redirects=True, stream=stream)
        assert resp.status_code == 200
        body = await resp.json() if stream else resp.json()
        assert body["message"] == "home"
        assert len(resp.history) == 1
        assert resp.history[0].status_code == 302
        assert resp.url == "asgi://default/path/to/home"
