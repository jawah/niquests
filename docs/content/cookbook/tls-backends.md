# Use OpenSSL, Rustls and BoringSSL in one process { #compare-two-tls-backends }

Give each `AsyncSession` its own TLS backend and connect all three to the same HTTPS server. This example uses `trustme` to issue a temporary certificate for a local server. It runs offline and keeps certificate verification enabled.

```sh
pip install "niquests[rtls,utls]" "urllib3-future>=2.22.900,<3" trustme
```

```{.python .record-tls-backends}
import asyncio
import ssl

import trustme
from niquests import AsyncSession, TLSConfiguration


async def fetch(backend, url, verify=True):
    tls = TLSConfiguration(backend=backend)
    async with AsyncSession(tls_configuration=tls, verify=verify, timeout=15) as session:
        response = await session.get(url)
        response.raise_for_status()
        info = response.conn_info
        return backend, info.http_version.value, info.tls_version.name, response.status_code


async def reply(reader, writer):
    await reader.readuntil(b"\r\n\r\n")
    writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
    await writer.drain()
    writer.close()
    await writer.wait_closed()


async def main():
    ca = trustme.CA()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ca.issue_cert("127.0.0.1").configure_cert(context)

    server = await asyncio.start_server(reply, "127.0.0.1", 0, ssl=context)
    async with server:
        port = server.sockets[0].getsockname()[1]
        url = f"https://127.0.0.1:{port}/"
        with ca.cert_pem.tempfile() as ca_file:
            calls = [fetch(name, url, verify=ca_file) for name in ("ssl", "rtls", "utls")]
            for result in await asyncio.gather(*calls):
                print(*result)


asyncio.run(main())
```

## Read the result

Expect one line each for Python’s `ssl` module (typically OpenSSL), `rtls` (Rustls) and `utls` (BoringSSL). The local server speaks HTTP/1.1. The next two columns show the negotiated TLS version and HTTP status.

For your own API, call `await fetch("rtls", url)` to use the default trust store. The backend selection applies to TLS over TCP. If the server negotiates HTTP/3, qh3 handles the QUIC handshake.

[Switch TLS backends](../guide/backends.md) · [Choose a backend in the session builder](../tools/session.md?section=tls)
