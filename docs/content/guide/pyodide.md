# Run in the browser with Pyodide

## Make a browser request { #running-in-the-browser-pyodide }

*Added in 3.18.0.*

Niquests detects [Pyodide](https://pyodide.org) automatically. Send a request using the same API as on the desktop, then try changing the URL. The examples below use HTTPBingo, a public test service.

!!! warning

    Synchronous interfaces require a JSPI-capable browser or Node.js
    runtime. Modern builds of Firefox, Chrome, and Node.js support JSPI.

=== "Sync"

    ```{.python .play}
    import niquests

    url = "https://httpbingo.org/get"
    resp = niquests.get(url)
    print(resp.json())
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests


    async def main():
        url = "https://httpbingo.org/get"
        resp = await niquests.aget(url)
        print(resp.json())


    asyncio.run(main())
    ```

!!! note

    Although Niquests exposes synchronous HTTP interfaces, prefer
    `async`/`await` in browsers, whose networking APIs are asynchronous.

WebSocket and SSE use the same API as in the [WebSocket](websockets.md) and [SSE](sse.md) guides:

=== "Sync"

    ```{.python .play}
    from niquests import Session

    with Session() as s:
        # Send one message over the browser's WebSocket.
        resp = s.get("wss://httpbingo.org/websocket/echo")
        resp.extension.send_payload("Hello")
        print(resp.extension.next_payload())
        resp.extension.close()

        # Read three events from a streaming HTTP response.
        resp = s.get("sse://httpbingo.org/sse?count=3&duration=1")
        while not resp.extension.closed:
            event = resp.extension.next_payload()
            if event is None:
                break
            print(event.event, event.data)
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    from niquests import AsyncSession


    async def main():
        async with AsyncSession() as s:
            # Send one message over the browser's WebSocket.
            resp = await s.get("wss://httpbingo.org/websocket/echo")
            await resp.extension.send_payload("Hello")
            print(await resp.extension.next_payload())
            await resp.extension.close()

            # Read three events from a streaming HTTP response.
            resp = await s.get("sse://httpbingo.org/sse?count=3&duration=1")
            while not resp.extension.closed:
                event = await resp.extension.next_payload()
                if event is None:
                    break
                print(event.event, event.data)


    asyncio.run(main())
    ```

### What the browser controls

Under Pyodide, the browser's network stack handles the actual connections.
Some behavior differs from ordinary CPython. These are properties of the
browser sandbox rather than Niquests limitations:

- **DNS resolution** is handled by the browser. Custom resolvers, DNS over HTTPS, and protocol toggles have no effect.
- **TLS** is handled by the browser. The `verify`, `cert`, and
  `tls_configuration` parameters are ignored, and the browser uses its own certificate
  store. Consequently, `response.conn_info` is unset.
- **CORS applies**. The remote server must include the appropriate `Access-Control-Allow-Origin` headers, or the browser will block the request.
- `response.http_version` is `None`. The browser
  does not expose the negotiated HTTP protocol.
- **Certain headers cannot be set**. The browser forbids overriding `Host`, `Origin`, `Cookie`, `Connection`, and other [forbidden headers](https://developer.mozilla.org/en-US/docs/Glossary/Forbidden_header_name).
- **In-process apps** work with `Session(app=wsgi_app)` and `AsyncSession(app=asgi_app)`. The synchronous ASGI adapter starts a background thread, which the playground cannot provide.
- **No HTTP+Unix sockets**. Unix domain sockets are not available in the browser environment.
- **Pool sizing, HTTP version toggles, and multiplexing settings** are silently ignored because the browser manages its own connection pool.
- **Redirect history is unavailable** through the browser sandbox.
- **Disabling automatic redirects is unsupported** because intermediate responses are opaque to browser code.
- **Application-level proxy configuration is unavailable** because the browser or operating system controls proxies outside WASM/JavaScript.
- **`pre_send` and `early_response` hooks** are silently ignored.
- **Extras** such as `socks`, `ocsp`, `speedups`, and `zstd` are unavailable or unused in WASM.

These restrictions apply to all code running inside the browser sandbox.

### Scheme mapping

The scheme prefixes work exactly as elsewhere:

- `sse://` maps to `https://` for SSE
- `psse://` maps to `http://` for plaintext SSE
- `wss://` and `ws://` use the browser's native WebSocket

## Pyodide and browser constraints

For custom DNS, TLS, proxies or connection pooling, [install Niquests locally](../user/install.md). The browser controls these settings, along with credential policy, mixed content and cross-origin access. Browser WebSockets and SSE use native browser facilities.

Use the [playground](../playground/index.md) to try an async request or read about [sessions and prepared requests](../user/advanced.md).

## Next steps

- [Run the same client locally and in Pyodide](../cookbook/browser-client.md)
- [Exchange WebSocket messages](websockets.md)
- [Subscribe to server events](sse.md)
- [Compare runtimes](../tools/compatibility.md)
- [Request functions](../api/functions.md)
