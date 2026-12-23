---
template: interactive.html
tool: architecture
hide: [toc]
---

# Inside Niquests

Trace which part of the client prepares a request, opens a connection and produces a response. Select an environment and a step to see how the path changes, or [find the source and tests](#code-map) for a feature.

<div id="workbench"></div>

## How 100 requests share a pool { #scheduler }

A connection can take more work while it has a free stream. When every connection is full, the remaining requests wait. As a stream finishes, the scheduler can assign another request to the connection that freed it.

<div id="scheduling" role="group" aria-label="Simulated connection pool"></div>

Try slowing the first connection. The others take more of the waiting requests. A request already in flight stays on its original connection.

This illustration starts with a fixed set of open connections to the same origin. It uses simulated durations and a small stream limit so you can follow each request. In a real [connection pool](../guide/pooling.md), the transport can also open new connections. HTTP/2 and HTTP/3 stream limits depend on the peer.

[Build a session](session.md) · [Use multiplexing](../guide/multiplexing.md)

## The shared request API

A [Session or AsyncSession](../api/sessions.md) holds defaults. A [PreparedRequest](../api/models.md#niquests.PreparedRequest) combines them with the current method, URL, headers and body. Authentication and request hooks can participate before the adapter sends it.

## Where the paths diverge

- **Native Python**. An [HTTP adapter](../api/adapters.md) uses urllib3-future pools, DNS resolvers and protocol implementations. The selected transport handles HTTP/1.1, HTTP/2 or HTTP/3.
- **Browser**. The [Pyodide adapter](../guide/pyodide.md) uses browser APIs. The browser manages network connections, CORS and TLS.
- **WSGI and ASGI**. An [application adapter](../guide/testing.md) translates the request into a direct application call. No network connection is necessary.
- **WASI HTTP**. A [WASI host](../guide/wasi.md) can provide HTTP through WIT interfaces. A component with socket capabilities can use a separate, socket-based path.

## Back to your Python code

The adapter builds a [Response](../api/models.md#niquests.Response). Sessions handle response hooks, cookies and redirect policy. A streamed response can leave the body available for [incremental reads](../guide/streaming.md).

[Runtime compatibility](compatibility.md) · [Inspect network timings](../guide/timings.md)

## Find the source and tests { #code-map }

Start with the behavior you can observe. For example, Niquests selects a WebSocket extension in the adapter. The native wire protocol lives in [urllib3-future](https://github.com/jawah/urllib3.future), while a browser uses its own WebSocket implementation. Check the relevant client before changing a shared layer.

Choose a feature to build its test command. The file links open the implementation in `src/niquests/` and an existing test in `tests/` on GitHub.

{{code_map}}

[Write a regression test](../dev/contributing/writing-tests.md) · [Explore advanced environments](../dev/contributing/advanced-tests.md)
