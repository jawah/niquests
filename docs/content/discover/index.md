# Discover Niquests

Start with a [single request](../user/quickstart.md), [run Python in your browser](../playground/index.md) or browse [runnable examples](../cookbook/index.md).

## Explore interactively

- [Convert cURL to Python](../tools/curl.md){ data-icon="panels-top-left" }
  Generate a script from a sample request in your browser.
- [Build a session](../tools/session.md){ data-icon="sliders-horizontal" }
  Choose HTTP versions, a DNS resolver, a TLS backend and connection settings. Download a sync or async script.
- [Trace a request](../tools/lifecycle.md){ data-icon="route" }
  Follow a request from DNS to the first response.
- [Look up an exception](../tools/exceptions.md){ data-icon="braces" }
  Find the relevant handler and recovery steps.
- [Check runtime support](../tools/compatibility.md){ data-icon="blocks" }
  Compare desktop Python with browser and WASI transports.
- [Explore the architecture](../tools/architecture.md){ data-icon="network" }
  See which part of the stack handles each operation.

## Send and receive

- [Reuse connections](../user/advanced.md){ data-icon="layers" }
  Keep cookies, headers and connection pools across requests.
- [Prepare a request](../guide/prepared.md){ data-icon="file-code" }
  Inspect the final body and headers before sending.
- [Size a connection pool](../guide/pooling.md){ data-icon="network" }
  Set limits for cached origins and connections.
- [Run requests concurrently](../guide/async.md){ data-icon="workflow" }
  Schedule independent calls with an async session.
- [Multiplex responses](../guide/multiplexing.md){ data-icon="network" }
  Issue several requests before waiting for the first response.
- [Stream a download](../guide/streaming.md){ data-icon="download" }
  Process chunks as they arrive and track progress.
- [Upload a file](../guide/uploads.md){ data-icon="file-code" }
  Send large bodies and report the bytes transferred.
- [Handle errors](../guide/errors.md){ data-icon="clock" }
  Set timeouts and handle failed requests.

## Control the network

- [Switch TLS backends](../guide/backends.md){ data-icon="shield-check" }
  Use OpenSSL, Rustls and BoringSSL in the same process.
- [Configure TLS fingerprints](../guide/fingerprints.md){ data-icon="fingerprint" }
  Choose a browser-like handshake with BoringSSL.
- [Use Encrypted Client Hello](../guide/ech.md){ data-icon="shield-check" }
  Check whether the server accepted ECH.
- [Check certificate status](../guide/revocation.md){ data-icon="badge-check" }
  Configure OCSP and CRL checks for a session.
- [Use HTTP/2 and HTTP/3](../guide/http3.md){ data-icon="zap" }
  Check the negotiated protocol and preload a QUIC endpoint.
- [Choose a DNS resolver](../guide/dns.md){ data-icon="globe" }
  Resolve names over HTTPS, TLS, UDP or QUIC.
- [Race IPv4 and IPv6](../guide/happy-eyeballs.md){ data-icon="workflow" }
  Try another address while the first connection is pending.
- [Inspect a connection](../guide/timings.md){ data-icon="route" }
  See how much time went into DNS, TCP and TLS.

## Build live applications

- [Exchange WebSocket messages](../guide/websockets.md){ data-icon="radio" }
  Send text and binary messages over a persistent connection.
- [Subscribe to server-sent events](../guide/sse.md){ data-icon="cable" }
  Read one event at a time from a stream.
- [Test WSGI and ASGI apps](../guide/testing.md){ data-icon="flask-conical" }
  Call an application directly without starting a server.
- [Run Python in a browser](../guide/pyodide.md){ data-icon="panels-top-left" }
  Use Pyodide and see which settings the browser controls.
- [Build a WASI component](../guide/wasi.md){ data-icon="blocks" }
  Choose a transport and grant the component network access.
- [Explore extensions](../community/extensions.md){ data-icon="blocks" }
  Find caching, testing and OpenTelemetry packages or check Requests compatibility.

## Bring an existing project

Migrate from [HTTPX](../dev/migrate.md#httpx), [aiohttp](../dev/migrate.md#aiohttp) or [Requests](../dev/migrate.md#requests), or [install the Niquests agent skill](../agents.md).
