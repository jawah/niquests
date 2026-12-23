# Niquests WebSockets, server-sent events and runtimes

## Choose the event API

| Input | Read it with |
| --- | --- |
| HTTP response with one JSON document per line | `stream=True` and `iter_lines()` |
| Server-sent events over HTTPS | `s.get("sse://host/path")` and `r.extension.next_payload()` |
| Server-sent events over plaintext HTTP | `psse://host/path` for an intentionally plaintext endpoint |
| Bidirectional WebSocket | `wss://` or `ws://` and the extension's `send_payload` and `next_payload` |

Use an ordinary `Session` or `AsyncSession` here. Calling `get` with the extension scheme selects the protocol. With a session `base_url` you can also use `s.get("/events", override_scheme="sse")`. Plain `https://` with `stream=True` gives an HTTP body reader. Check the handshake and `r.extension` before consuming events. A rejected upgrade can return a normal HTTP response. Avoid generic JSON parsing or a blanket requirement for status 200 on an upgraded connection.

## Receive SSE

```python
async def read_events(session, url, handle):
    response = await session.get(url, timeout=(3, 30))
    response.raise_for_status()
    stream = response.extension
    if stream is None:
        raise ValueError("Expected an SSE response")
    try:
        while True:
            event = await stream.next_payload()
            if event is None:
                break
            if await handle(event) is False:
                break
    finally:
        await stream.close()
```

Pass an SSE URL and an async handler. Multiple `data:` lines form one event. Use `event.data`, `event.event`, `event.id`, `event.retry` and `event.json()` for JSON data. `next_payload(raw=True)` returns an unparsed event. Treat `None` as end of stream. The synchronous version uses `event = stream.next_payload()` and `stream.close()` without `await`.

Choose a read timeout compatible with the feed's heartbeat. Let the consumer finish before fetching another event or use a bounded queue. If the service supports resumption, remember the last successfully processed ID and supply `Last-Event-ID` when reconnecting. Bound reconnection attempts and account for duplicate delivery.

## Exchange WebSocket messages

```python
async def exchange(session, url, message):
    response = await session.get(url, timeout=(3, 15))
    response.raise_for_status()
    ws = response.extension
    if ws is None:
        raise ValueError("WebSocket upgrade declined")
    try:
        await ws.send_payload(message)
        return await ws.next_payload()
    finally:
        await ws.close()
```

`ws` is the WebSocket extension. Use its message API with text or bytes. `next_payload()` yields text, bytes or `None` when the stream ends. Use `await ws.ping()` on supported native async backends. Synchronous sessions call `ws.ping()`, `send_payload`, `next_payload` and `close` without `await`. Keep the session open throughout the exchange.

For a long-lived connection, send multiple messages through one extension. Use one reader and dispatch complete messages to consumers. Close in `finally` on error, cancellation or an intentional early exit. Prefer `wss://` and `sse://` for remote services. Keep credentials out of event URLs.

| Native WebSocket choice | How to select it |
| --- | --- |
| Default | Install `niquests[ws]` for wsproto. `ws://` and `wss://` prefer it when available. |
| websockets backend | Install `niquests[ws-fast]` and use `ws+fast://` or `wss+fast://`. Requires Python 3.9+ and urllib3-future 2.25.900+. This backend uses HTTP/1.1. |
| Extended CONNECT | Use `wss+rfc8441://` with a compatible backend and server. `multiplexed=True` alone does not select this mode. |

For local ASGI tests use `AsyncSession(app=app)` with `wss://default/echo` or `sse://default/events`. WSGI supports SSE only among these two extensions.

## Pyodide

Prefer `await niquests.aget(url)`. Top-level await works in the playground. Native scripts typically use an async function. Synchronous browser calls require JSPI. Browser networking controls CORS, cookies, forbidden headers, DNS, TLS, redirects and pooling. Expect missing `conn_info`, `http_version` and redirect history. A custom resolver, client certificate or protocol flag cannot configure browser networking.

The browser can run WebSocket and SSE examples. Check browser origin policy and endpoint support before changing Python. Do not ship secrets in a playground or client-side bundle. Reproduce native transport questions on native Python.

## WASI

Inspect the component's WIT world and host grants first. WASI HTTP delegates connections to the host and limits socket-level configuration and observations. Socket-enabled builds can support native pooling and transport features with the matching urllib3-future version, backend and host capabilities. Check Preview 2 versus Preview 3 and synchronous versus async support in the deployed stack. Use the narrowest grants needed for the service. Test the actual component rather than inferring behavior from desktop Python.
