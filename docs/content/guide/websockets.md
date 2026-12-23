# WebSockets

## Quick start

The echo server sends back the message you write. Try changing the text, then inspect the value of `reply`. Pyodide uses the browser's built-in WebSocket support.

=== "Sync"

    ```{.python .play}
    from niquests import Session

    with Session() as s:
        resp = s.get("wss://httpbingo.org/websocket/echo")
        resp.extension.send_payload("Hello from Niquests")
        reply = resp.extension.next_payload()
        print(reply)
        resp.extension.close()
    ```

=== "Async"

    ```{.python .play .home-echo}
    import asyncio
    from niquests import AsyncSession

    message = "Hello from Niquests"
    url = "wss://httpbingo.org/websocket/echo"


    async def main():
        async with AsyncSession() as s:
            response = await s.get(url)
            ws = response.extension
            await ws.send_payload(message)
            reply = await ws.next_payload()
            print(reply)
            await ws.close()


    asyncio.run(main())
    ```

## Choose a native backend { #websockets }

*Added in 3.9.*

Use `Session.get()` with a `ws://` or `wss://` URL. After the handshake, `response.extension` lets you send and receive messages.

Run `pip install "niquests[ws]"` to use the `wsproto` backend, or
`pip install "niquests[ws-fast]"` to use the `websockets` package from PyPI.
The `websockets` backend requires Python 3.9 or newer and urllib3-future
2.25.900 or newer, and supports WebSocket over HTTP/1.1. Both backends expose
the same synchronous and asynchronous extension API.

Plain `ws://` and `wss://` URLs prefer `wsproto` when it is installed
and fall back to `websockets` otherwise. To explicitly select `websockets`, use
`ws+fast://` or `wss+fast://`, for example `wss+fast://echo.websocket.org`.
Run `python -m niquests.help` to check which backend is selected by default.

On native Python, a WebSocket URL requires an installed backend. If the server rejects the upgrade, `resp.extension` is `None`. Check it before sending or reading a message.

### Inspect a native WebSocket handshake

For a successful browser connection Niquests reports `101`. The browser manages the handshake. To inspect the actual upgrade response, run the example on native Python and check `response.status_code` and `response.headers`.

### WebSocket and HTTP/2+

By default, Niquests negotiates WebSocket over HTTP/1.1. It can also use the
extended CONNECT mechanism from [RFC 8441](https://www.rfc-editor.org/rfc/rfc8441.html) over HTTP/2 or HTTP/3. Few servers
support WebSocket over a multiplexed connection; use a URL such as
`wss+rfc8441://example.com` to request this mode.

!!! warning

    `echo.websocket.org` does not support WebSocket over HTTP/2.

### Ping and pong

When you call `next_payload()`, Niquests replies to incoming pings. Send your own ping if you need to check the connection proactively.

=== "Sync"

    ```{.python .record-ws-ping}
    from niquests import Session

    with Session() as session:
        response = session.get("wss://httpbingo.org/websocket/echo")
        ws = response.extension
        try:
            ws.ping()
            ws.send_payload("After ping")
            print(ws.next_payload())
        finally:
            ws.close()
    ```

=== "Async"

    ```{.python .record-ws-ping_async}
    import asyncio
    from niquests import AsyncSession


    async def main():
        async with AsyncSession() as session:
            response = await session.get("wss://httpbingo.org/websocket/echo")
            ws = response.extension
            try:
                await ws.ping()
                await ws.send_payload("After ping")
                print(await ws.next_payload())
            finally:
                await ws.close()


    asyncio.run(main())
    ```

You can use the elementary methods provided by Niquests to construct your own logic.

### Binary and text messages

You may use
`next_payload` and
`send_payload(...)`
with `str` or `bytes`.

If `next_payload`
returns bytes, the message is binary. If it returns a
string, the message is text.

The same distinction applies to
`send_payload(...)`:
strings produce text
messages, while bytes produce binary messages.

!!! warning

    Niquests does not buffer incomplete messages. It returns each
    received chunk as is.

!!! note

    If
    `next_payload`
    returns `None`, the remote peer has closed the
    connection.

### Others

Other features, including proxies, Happy Eyeballs, and thread/task safety, also
apply to WebSocket connections. See the relevant sections for details.

### Example with concurrency

With urllib3-future 2.25.900 or newer, both WebSocket backends support full-duplex
communication over HTTP/1.1. One thread or task can call `send_payload()` or
`ping()` while another waits in `next_payload()`.

Concurrent readers are serialized, and read timeouts still apply. A blocking
TLS read that has already started can still delay a concurrent writer.

Send two messages while a separate thread or task reads the replies. The first send gives the reader a message to wait for. Close the extension when both replies have arrived.

=== "Sync"

    ```{.python .record-duplex}
    from concurrent.futures import ThreadPoolExecutor
    from niquests import Session

    with Session(timeout=10) as session:
        ws = session.get("wss://httpbingo.org/websocket/echo").extension
        try:
            ws.send_payload("one")
            with ThreadPoolExecutor(max_workers=1) as pool:
                first = pool.submit(ws.next_payload)
                ws.send_payload("two")
                print(first.result())
            print(ws.next_payload())
        finally:
            ws.close()
    ```

=== "Async"

    ```{.python .record-duplex_async}
    import asyncio
    from niquests import AsyncSession


    async def main():
        async with AsyncSession(timeout=10) as session:
            ws = (await session.get("wss://httpbingo.org/websocket/echo")).extension
            try:
                await ws.send_payload("one")
                first = asyncio.create_task(ws.next_payload())
                await ws.send_payload("two")
                print(await first)
                print(await ws.next_payload())
            finally:
                await ws.close()


    asyncio.run(main())
    ```

## Next steps

- [Receive order notifications over a WebSocket](../cookbook/websocket.md)
- [Subscribe to server events](sse.md)
- [Run Python in the browser](pyodide.md)
- [Test an app in memory](testing.md)
- [Request and response API](../api/models.md)
