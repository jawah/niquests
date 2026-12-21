from __future__ import annotations

import asyncio
import json
import typing

import pytest
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import JSONResponse
from niquests.packages.urllib3.contrib.webextensions.sse import ServerSentEvent
from starlette.responses import RedirectResponse, StreamingResponse

from niquests import AsyncSession, RetryConfiguration, Session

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
async def test_asgi_basic():
    async with AsyncSession(app=app) as s:
        resp = await s.get("/hello", params={"foo": "bar", "channels": [0, 3]})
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
async def test_asgi_aiter():
    async def fake_aiter() -> typing.AsyncIterator[bytes]:
        for _ in range(32):
            yield b"foobar"
            await asyncio.sleep(0)

    async with AsyncSession(app=app) as s:
        resp = await s.post("/echo", data=fake_aiter())
        assert resp.status_code == 200
        assert resp.json()["path"] == "/echo"
        assert resp.json()["body"] == "foobar" * 32


@pytest.mark.asyncio
async def test_asgi_stream_response():
    async with AsyncSession(app=app) as s:
        resp = await s.post(
            "/echo",
            data=b"foobar" * 32,
            stream=True,
        )
        assert resp.status_code == 200

        body = b""

        async for chunk in await resp.iter_content(6):
            body += chunk

        payload = json.loads(body)

        assert payload["path"] == "/echo"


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


def test_thread_asgi_basic():
    with Session(app=app) as s:
        resp = s.get("/hello", params={"foo": "bar", "channels": [0, 3]})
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


def test_thread_asgi_stream_response():
    with Session(app=app) as s:
        with pytest.raises(ValueError):
            s.post(
                "/echo",
                data=b"foobar" * 32,
                stream=True,
            )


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
async def test_asgi_sse_final_body():
    async def events(scope, receive, send):
        await send({"type": "http.response.start", "status": 200})
        await send({"type": "http.response.body", "body": b"data: done\n\n"})

    async with AsyncSession(app=events) as s:
        resp = await s.get("sse://default/events")
        assert (await resp.extension.next_payload()).data == "done"
        assert await resp.extension.next_payload() is None
        assert resp.extension.closed


@pytest.mark.asyncio
async def test_asgi_sse_closed_before_headers():
    from niquests.packages.urllib3.exceptions import MaxRetryError

    async def disconnect(scope, receive, send):
        return

    async with AsyncSession(app=disconnect, retries=0) as s:
        with pytest.raises(MaxRetryError) as exc_info:
            await s.get("sse://default/events")
        assert isinstance(exc_info.value.reason, ConnectionError)
        assert "before sending response headers" in str(exc_info.value.reason)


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
    async def failing_app(scope, receive, send):
        assert (await receive())["type"] == "lifespan.startup"
        await send({"type": "lifespan.startup.failed", "message": "startup failed"})

    with Session(app=failing_app) as s:
        with pytest.raises(RuntimeError, match="startup failed"):
            s.get("/")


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


def test_thread_asgi_sse_close_propagates_app_error():
    async def events(scope, receive, send):
        await send({"type": "http.response.start", "status": 200})
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            raise RuntimeError("stream cleanup failed")

    local_app = FastAPI()
    local_app.mount("/events", events)
    with Session(app=local_app) as s:
        resp = s.get("sse://default/events/")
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
