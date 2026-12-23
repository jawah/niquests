# Test WSGI and ASGI apps

## Call an app in memory { #wsgiasgi-application-testing }

*Added in 3.17.0.*

You can call an application directly without starting a server. This example runs an entire ASGI exchange in memory. Edit the application's response and run it again.

```{.python .play}
import asyncio
from niquests import AsyncSession


async def app(scope, receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"Hello from ASGI"})


async def main():
    async with AsyncSession(app=app) as s:
        response = await s.get("/hello")
        print(response.status_code, response.text)


asyncio.run(main())
```

!!! warning

    In-process adapters ignore connection-specific settings such as
    HTTP version toggles, pool sizing, and multiplexing.

### ASGI applications (async)

With FastAPI installed, pass the app directly to `AsyncSession`. The first request returns buffered JSON. The second reads the body in chunks.

If the app needs startup and shutdown events, manage its lifespan in your async test fixture. For a synchronous test, [`Session(app=app)` handles lifespan automatically](../cookbook/fastapi-dependency.md).

```{.python .record-fastapi-stream}
import asyncio
from niquests import AsyncSession
from fastapi import FastAPI, Request

app = FastAPI()

@app.get("/hello")
async def hello(request: Request):
    return {"message": "hello from asgi"}

@app.api_route("/echo", methods=["GET", "POST"])
async def echo(request: Request):
    body = await request.body()
    return {"body": body.decode()}

async def main():
    async with AsyncSession(app=app) as session:
        r = await session.get("/hello")
        print(r.status_code, r.json())
        async with await session.post("/echo", data=b"foobar", stream=True) as response:
            async for chunk in await response.iter_content(6):
                print(chunk)


asyncio.run(main())
```

**WebSocket and SSE**

*Added in 3.18.0.*

Use a WebSocket URL for two-way messages and an SSE URL for a stream of events.
Both clients below connect to the same FastAPI routes in memory.

=== "Sync"

    ```{.python .record-fastapi-extensions}
    from niquests import Session
    from fastapi import FastAPI, WebSocket
    from starlette.responses import StreamingResponse

    app = FastAPI()

    @app.websocket("/ws-echo")
    async def ws_echo(websocket: WebSocket):
        await websocket.accept()
        data = await websocket.receive_text()
        await websocket.send_text(f"echo: {data}")
        await websocket.close()

    @app.get("/sse-events")
    async def sse_events():
        async def generate():
            for i in range(3):
                yield f"event: message\ndata: event {i}\n\n"
        return StreamingResponse(generate(), media_type="text/event-stream")


    with Session(app=app) as s:
        resp = s.get("wss://default/ws-echo")

        resp.extension.send_payload("Hello")
        print(resp.extension.next_payload())  # "echo: Hello"

        resp.extension.close()
        resp = s.get("sse://default/sse-events")

        while not resp.extension.closed:
            event = resp.extension.next_payload()
            if event is None:
                break
            print(event)  # ServerSentEvent(event='message', data='event 0')
    ```

=== "Async"

    ```{.python .record-fastapi-extensions_async}
    import asyncio
    from niquests import AsyncSession
    from fastapi import FastAPI, WebSocket
    from starlette.responses import StreamingResponse

    app = FastAPI()

    @app.websocket("/ws-echo")
    async def ws_echo(websocket: WebSocket):
        await websocket.accept()
        data = await websocket.receive_text()
        await websocket.send_text(f"echo: {data}")
        await websocket.close()

    @app.get("/sse-events")
    async def sse_events():
        async def generate():
            for i in range(3):
                yield f"event: message\ndata: event {i}\n\n"
        return StreamingResponse(generate(), media_type="text/event-stream")


    async def main():
        async with AsyncSession(app=app) as s:
            # WebSocket
            resp = await s.get("wss://default/ws-echo")
            await resp.extension.send_payload("Hello")
            print(await resp.extension.next_payload())  # "echo: Hello"
            await resp.extension.close()

            # SSE
            resp = await s.get("sse://default/sse-events")
            while not resp.extension.closed:
                event = await resp.extension.next_payload()
                if event is None:
                    break
                print(event)

    asyncio.run(main())
    ```

!!! note

    You can also use an ASGI app with a synchronous session. Ordinary
    ASGI response bodies are buffered in that mode, so `stream=True` does not
    provide incremental body delivery. WebSocket and SSE still stream through
    `response.extension` as shown above. The synchronous adapter handles ASGI
    lifespan startup and shutdown events automatically.

### WSGI applications (sync)

With Flask installed, use `Session(app=app)` to exercise the WSGI routes. Read the second response with `iter_content()` before accessing the complete body.

```{.python .record-flask-stream}
from niquests import Session
from flask import Flask, request, jsonify

app = Flask(__name__)

@app.route("/hello")
def hello():
    return jsonify({"message": "hello from wsgi"})

@app.route("/echo", methods=["GET", "POST"])
def echo():
    return jsonify({"body": request.get_data(as_text=True)})

with Session(app=app) as session:
    r = session.get("/hello")
    print(r.status_code, r.json())
    with session.post("/echo", data=b"foobar", stream=True) as response:
        for chunk in response.iter_content(6):
            print(chunk)
```

**Server-sent events**

*Added in 3.18.0.*

The WSGI app can yield events one at a time. Read them through `response.extension`.

```{.python .record-flask-events}
from niquests import Session
from flask import Flask, Response

app = Flask(__name__)

@app.route("/sse-events")
def sse_events():
    def generate():
        for i in range(3):
            yield f"event: message\ndata: event {i}\n\n"
    return Response(generate(), mimetype="text/event-stream")


with Session(app=app) as s:
    resp = s.get("sse://default/sse-events")

    while not resp.extension.closed:
        event = resp.extension.next_payload()
        if event is None:
            break
        print(event)  # ServerSentEvent(event='message', data='event 0')
```

!!! warning

    The WSGI adapter is request/response-only and does not support
    WebSocket. Use an ASGI application for WebSocket testing.

## Next steps

- [Test FastAPI and Flask endpoints](../cookbook/fastapi-test.md)
- [Test individual HTTP calls](../extensions/testing.md)
- [Connect to a Unix socket](unix-sockets.md)
- [Exchange WebSocket messages](websockets.md)
- [Session API](../api/sessions.md)
