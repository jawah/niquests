---
template: tools.html
tool: lifecycle
hide: [toc]
---

# Request lifecycle

Follow a request from a hostname to a response. Select a stage to see the corresponding Niquests attributes and a Python example.

<div id="interactive"></div>

## Interpret the timings

The diagram shows a simplified, direct HTTPS exchange. A reused connection can skip DNS and handshakes. On HTTP/3 the QUIC and TLS handshakes are integrated. They can overlap, so adding every timing together can count time twice.

`response.elapsed` measures how long the client waited to establish a response. Measure body consumption separately when streaming. Some transports omit individual measurements and return `None`.

[Connection pools](../guide/pooling.md) · [Timings](../guide/timings.md) · [Event hooks](../guide/hooks.md)
