# Unix domain sockets

Send HTTP requests to a service listening on a local socket. You need the path to the socket and permission to use it.

## Connect to a local service { #unix-sockets }

*Added in 3.17.0.*

!!! warning

    Unix domain sockets are available only on Linux and Unix-like
    systems. They support HTTP/1.1 and cleartext HTTP/2 (h2c), not HTTP/3.

Niquests natively supports connecting to services through Unix domain sockets.
This is useful for local services, such as the Docker Engine API, databases, or
any application that exposes an HTTP API over a Unix socket.

### Basic usage

Use `http+unix://` with a URL-encoded socket path. Pass the path as the first argument when you run these scripts. The recordings use a local demo service on `example.sock`. Replace the path and routes with your own.

=== "Sync"

    ```{.python .record-unix-request}
    import sys
    from urllib.parse import quote
    from niquests import Session

    socket = quote(sys.argv[1], safe="")
    with Session() as session:
        r = session.get(f"http+unix://{socket}/version")
        print(r.status_code, r.json())
    ```

=== "Async"

    ```{.python .record-unix-request_async}
    import asyncio
    import sys
    from urllib.parse import quote
    from niquests import AsyncSession


    async def main():
        socket = quote(sys.argv[1], safe="")
        async with AsyncSession() as session:
            r = await session.get(f"http+unix://{socket}/version")
            print(r.status_code, r.json())


    asyncio.run(main())
    ```

!!! tip

    Use the `base_url` parameter on a session to avoid repeatedly writing
    `http+unix://%2Fvar%2Frun%2Fdocker.sock/`.

!!! warning

    To use h2c over a Unix socket, disable HTTP/1.1 with
    `Session(disable_http1=True)`. Few services support this configuration.

### URL format

The Unix socket URL follows this pattern:

```text
http+unix://<url-encoded-socket-path>/<api-path>
```

For example, to access `/var/run/docker.sock` with path `/version`:

- Socket path: `/var/run/docker.sock`
- URL-encoded: `%2Fvar%2Frun%2Fdocker.sock`
- Full URL: `http+unix://%2Fvar%2Frun%2Fdocker.sock/version`

!!! tip

    Use `urllib.parse.quote(path, safe='')` to URL-encode socket paths programmatically.

!!! warning

    Use lowercase socket paths without a trailing dot. Niquests treats
    the encoded path as a hostname, lowercases it and strips trailing dots.
    On a case-sensitive filesystem, `/tmp/App.sock` can therefore connect to
    `/tmp/app.sock`. Likewise, `/tmp/app.sock.` can connect to `/tmp/app.sock`.
    If the normalized path does not exist, the connection fails.

### Concurrent connections

Set `base_url` once, then use relative paths. For independent requests, use a thread pool or `asyncio.gather`.

=== "Sync"

    ```{.python .record-unix-concurrent}
    import sys
    from concurrent.futures import ThreadPoolExecutor
    from urllib.parse import quote
    from niquests import Session

    socket = quote(sys.argv[1], safe="")
    with Session(base_url=f"http+unix://{socket}") as session, ThreadPoolExecutor() as pool:
        responses = pool.map(session.get, ["/version", "/status"])
        for r in responses:
            print(r.json())
    ```

=== "Async"

    ```{.python .record-unix-concurrent_async}
    import asyncio
    import sys
    from urllib.parse import quote
    from niquests import AsyncSession


    async def main():
        socket = quote(sys.argv[1], safe="")
        async with AsyncSession(base_url=f"http+unix://{socket}") as session:
            responses = await asyncio.gather(session.get("/version"), session.get("/status"))
            for r in responses:
                print(r.json())


    asyncio.run(main())
    ```

### WebSockets and event streams over Unix sockets { #websocket-and-sse }

*Added in 3.18.0.*

The demo service sends two events, then echoes one WebSocket message.

=== "Sync"

    ```{.python .record-unix-events}
    import sys
    from urllib.parse import quote
    from niquests import Session

    socket = quote(sys.argv[1], safe="")
    with Session() as session:
        r = session.get(f"psse+unix://{socket}/sse")
        while True:
            event = r.extension.next_payload()
            if event is None:
                break
            print(event.data)

        ws = session.get(f"ws+unix://{socket}/ws")
        try:
            ws.extension.send_payload("Hello")
            print(ws.extension.next_payload())
        finally:
            ws.extension.close()
    ```

=== "Async"

    ```{.python .record-unix-events_async}
    import asyncio
    import sys
    from urllib.parse import quote
    from niquests import AsyncSession


    async def main():
        socket = quote(sys.argv[1], safe="")
        async with AsyncSession() as session:
            r = await session.get(f"psse+unix://{socket}/sse")
            while True:
                event = await r.extension.next_payload()
                if event is None:
                    break
                print(event.data)

            ws = await session.get(f"ws+unix://{socket}/ws")
            try:
                await ws.extension.send_payload("Hello")
                print(await ws.extension.next_payload())
            finally:
                await ws.extension.close()


    asyncio.run(main())
    ```

The `psse+unix://` scheme, rather than `http+unix://`, tells Niquests to
initialize `response.extension` for SSE.

Use `psse+unix://` for SSE and `ws+unix://` for WebSocket. The Unix socket
adapter does not support TLS. Both `sse+unix://` and `wss+unix://` raise
`InvalidSchema`. See [server-sent events](sse.md) and [WebSockets](websockets.md) for the corresponding APIs.

!!! warning

    `ws+unix://` requires you to have the `ws` extra installed.

## Next steps

- [Test an app in memory](testing.md)
- [Configure a proxy](proxies.md)
- [Session API](../api/sessions.md)
