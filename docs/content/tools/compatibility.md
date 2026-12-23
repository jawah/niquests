---
template: interactive.html
tool: compatibility
hide: [toc]
---

# Runtime compatibility

Select a cell for the requirements and relevant guide. The two WASI columns distinguish a component with socket access from one that delegates HTTP to its host.

<div class="runtime-picker" markdown="1">

<div id="workbench"></div>

| Feature | CPython | PyPy | Pyodide | WASI sockets | WASI HTTP |
| --- | --- | --- | --- | --- | --- |
| [Sync requests](../user/quickstart.md) | Native | Native | JSPI | Preview 2 | HTTP 0.2 |
| [Async requests](../guide/async.md) | Native | Native | Fetch | Preview 3 | HTTP 0.3 |
| [Stream downloads](../guide/streaming.md) | Native | Native | Fetch | Sockets | WIT streams |
| [HTTP/2](../guide/http3.md) | Negotiated | Negotiated | Browser | Negotiated | Host |
| [HTTP/3](../guide/http3.md) | qh3 | Check build | Browser | Check build | Host |
| [DNS resolution](../guide/dns.md) | Configurable | Configurable | Browser | Host grant | Host |
| [TLS configuration](../guide/backends.md) | Configurable | Check backend | Browser | Rustls | Host |
| [Connection timings](../guide/timings.md) | Native | Native | Unavailable | Transport | Unavailable |
| [WebSockets](../guide/websockets.md) | WS extra | WS extra | Browser API | Check build | Unavailable |
| [Server-sent events](../guide/sse.md) | Native | Native | Fetch | Sockets | WIT streams |

</div>

## Choose a deployment target

- **CPython and PyPy** use the native client. Check the wheels for optional backends on the specific interpreter and platform. Run `python -m niquests.help` to inspect the installed stack.
- **Pyodide** delegates to browser networking. Synchronous calls need JSPI. See [browser restrictions](../guide/pyodide.md#what-the-browser-controls) before relying on response metadata.
- **WASI** depends on the component world, imported interfaces and host grants. The [WASI guide](../guide/wasi.md) explains the socket and HTTP contracts.

“Check build” marks a feature that depends on the component and its dependencies. The table describes client capabilities and ownership. It cannot guarantee that a particular server, package build or host provides them.

[Inside Niquests](architecture.md) · [Installation](../user/install.md)
