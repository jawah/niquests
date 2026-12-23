# Use Niquests as a WSGI or ASGI test client

Pass the application directly as `app=`. Niquests mounts an adapter and chooses a local base URL. Use a relative path such as `"/echo"`. An explicit `https://...` request or base URL still selects a network adapter. Check redirect destinations too. For a route prefix use `wsgi://default/v1` or `asgi://default/v1`.

| Application | Session and capabilities |
| --- | --- |
| Flask, Django WSGI or a WSGI callable | `Session(app=app)` supports HTTP and SSE. Use ASGI for WebSockets. |
| FastAPI, Starlette or an ASGI callable with async tests | `AsyncSession(app=app)` supports incremental HTTP response streaming, WebSockets and SSE. Manage any required lifespan in the async fixture. |
| ASGI with synchronous tests | `Session(app=app)` bridges to an event loop in a thread and handles lifespan. Ordinary HTTP bodies are buffered even with `stream=True`. The extensions still stream. |

## WSGI with a session cookie

```python
from niquests import Session


def check_wsgi_cookie():
    def app(environ, start_response):
        if environ["PATH_INFO"] == "/set":
            start_response("200 OK", [("Set-Cookie", "theme=dark; Path=/")])
            return [b"saved"]
        start_response("200 OK", [("Content-Type", "text/plain")])
        return [environ.get("HTTP_COOKIE", "").encode("ascii")]

    with Session(app=app) as client:
        client.get("/set").raise_for_status()
        assert client.get("/echo").content == b"theme=dark"
```

## ASGI with a JSON body

This runs entirely in process. Call `await check_round_trip()` from an async test or `asyncio.run(check_round_trip())` in a script. Replace the app with the project's endpoint when testing a real integration.

```python
from niquests import AsyncSession


async def check_round_trip():
    async def app(scope, receive, send):
        assert scope["method"] == "POST"
        assert scope["path"] == "/echo"
        body = bytearray()
        while True:
            part = await receive()
            assert part["type"] == "http.request"
            body.extend(part.get("body", b""))
            if not part.get("more_body"):
                break
        await send({
            "type": "http.response.start", "status": 201,
            "headers": [(b"content-type", b"application/json")],
        })
        await send({"type": "http.response.body", "body": bytes(body)})

    async with AsyncSession(app=app) as client:
        response = await client.post("/echo", json={"count": 3})
        assert response.status_code == 201
        assert response.json() == {"count": 3}
```

For extension tests request `wss://default/echo` or `sse://default/events` with the app's route and use `response.extension`. Use `async with await client.get("/stream", stream=True) as r` to test an early exit from an ASGI HTTP stream.

## When to switch to a socket

App adapters bypass real DNS, TLS, connection pools and HTTP negotiation. Use a local HTTP server for transport retries and disconnects. Use a TLS peer with a test CA for trust, ALPN or multiplexing.

- **Slow batch.** On a controlled HTTP/2 peer, withhold the first reply until the second request arrives. Release the second first. Verify both logical results, connection count and that the fast result was usable early. Bound the wait and release gates on teardown. Check the HTTP/1.1 fallback separately.
- **Retry.** Have the local server return 503 then 200. Count exactly two requests for the intended GET policy. Repeat with persistent 503, verify the attempt ceiling and final response or exception. Include an operation that must never be replayed.
- **Streaming.** Compare actual output bytes. Test early exit and a server closing before its declared length. Check that the next request can complete and no partial file was published.
- **Migration.** Capture method, path, repeated query fields, redirect hops, relevant headers and payload at the peer. Assert the application's result and error mapping. Keep secrets out of snapshots.

## Trace a failure

Check the stage that raised. `ConnectTimeout` also derives from `ConnectionError`. Catch the most specific exception first. A failure during iteration can differ from one raised while obtaining headers. `HTTPError` has an HTTP response, while a connection failure may have none. Inspect `exc.response is not None` before reading it. Keep the original cause when translating exceptions.

For `MultiplexingError` check the session that submitted the requests, its lifetime and the first premature attribute access. For `StreamConsumedError` look for a prior reader, hook or debug print that materialized the body. For `UnrewindableBodyError` look for a second send after a redirect, challenge or retry. For `SSLError` verify the trust and identity setup on a fresh isolated session.

## Check an optimization

| Symptom | First experiment |
| --- | --- |
| Every call pays setup time | Check for top-level shortcuts in a loop or a session inside each task. Reuse a session and compare first and subsequent requests. |
| A batch finishes serially | Inspect `r.http_version` after gathering. Check for sequential awaits, premature lazy access or a slow callback. Compare with an ordinary async session on the same origin. |
| Throughput plateaus | Check for unread streams, connection capacity, peer stream limits, rate limiters, retries and slow sinks. Vary one concurrency limit at a time. |
| Memory grows with input count | Check for unbounded tasks, buffered responses retained until the last result, body-reading hooks and unbounded queues. |
| A port sends a different request | Compare actual query fields, media type, redirect chain and body on a local peer. Verify that session defaults and identity stay scoped to the intended calls. |

For throughput, count successful complete responses per wall-clock second and report errors separately. Hold origin, payload, protocol, limits, retries and body consumption constant. Separate cold connection setup from warm reuse. For streamed downloads count bytes through the last write. For interactive work measure time to the first useful result. A lazy submission time alone measures neither.
