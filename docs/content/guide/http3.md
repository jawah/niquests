# HTTP/2 and HTTP/3 in Python { #http2-and-http3 }

Niquests negotiates the HTTP version for each connection. Both `Session` and `AsyncSession` allow HTTP/2 and HTTP/3 by default when the transport supports them. To limit negotiation, set [`disable_http2=True` or `disable_http3=True`](#disable-http11-http2-andor-http3) on the session.

## HTTP/3 over QUIC

Niquests uses `qh3` for HTTP/3 over QUIC. Without it, you can still use HTTP/1.1 and HTTP/2. Check which protocols your installation supports.

```sh
python -m niquests.help
```

Read `response.http_version` to see which protocol the client and server negotiated. The values `11`, `20` and `30` mean HTTP/1.1, HTTP/2 and HTTP/3 respectively. To see a real HTTP/3 exchange, [replay the Cloudflare example](#specify-http3-capable-endpoint-preemptively).

=== "Sync"

    ```{.python .record-http-version}
    import niquests

    response = niquests.get("https://www.cloudflare.com/robots.txt")
    print(response.http_version)
    ```

=== "Async"

    ```{.python .record-http-version_async}
    import asyncio
    import niquests


    async def main():
        response = await niquests.aget("https://www.cloudflare.com/robots.txt")
        print(response.http_version)


    asyncio.run(main())
    ```

The underlying library understands the `Alt-Svc` header and looks for an
`h3` alternative service. Once a valid service is discovered, Niquests can
open a QUIC connection and caches that information in memory. Negotiation
depends on the peer, DNS and `Alt-Svc` information, cached state, network
conditions, and installed dependencies. Repeated calls do not guarantee a
particular HTTP/2-to-HTTP/3 sequence.

!!! note

    With urllib3.future 2.4 or later, Niquests can negotiate HTTP/3 without
    a preceding TCP connection when the peer advertises HTTP/3 in an HTTPS DNS
    record.

## Try HTTP/3 on the first request { #specify-http3-capable-endpoint-preemptively }

Register an HTTP/3-capable host before the first TLS-over-TCP handshake.

=== "Sync"

    ```{.python .record-http3}
    from niquests import Session

    with Session() as session:
        session.quic_cache_layer.add_domain("www.cloudflare.com")
        print("Requesting robots.txt over QUIC")
        response = session.get("https://www.cloudflare.com/robots.txt")
        print("Protocol", response.conn_info.http_version.value)
        print("Status", response.status_code)
    ```

=== "Async"

    ```{.python .record-http3_async}
    import asyncio
    from niquests import AsyncSession


    async def main():
        async with AsyncSession() as session:
            session.quic_cache_layer.add_domain("www.cloudflare.com")
            response = await session.get("https://www.cloudflare.com/robots.txt")
            print("Protocol", response.conn_info.http_version.value)
            print("Status", response.status_code)


    asyncio.run(main())
    ```

The client can now attempt QUIC immediately. Check the negotiated protocol in the response. A network that blocks UDP may prevent HTTP/3.

!!! note

    For servers that offer QUIC on a port other than 443, set `alt_port`.

```{.python .record-alt-port}
from niquests import Session

with Session() as session:
    session.quic_cache_layer.add_domain("example.org", alt_port=8544)
    print(session.quic_cache_layer[("example.org", 443)])
```

The original URL and authority stay the same. Niquests can try QUIC on UDP port 8544 for that origin.

!!! warning

    You cannot specify another hostname for security reasons.

!!! note

    Using a custom DNS resolver can solve the problem as we can probe the HTTPS record for the given hostname and connect directly using HTTP/3 over QUIC.

## Prevent a domain from auto-upgrading to HTTP/3

To prevent an Alt-Svc upgrade for one host:

=== "Sync"

    ```{.python .record-exclude-quic}
    from niquests import Session

    with Session() as session:
        session.quic_cache_layer.exclude_domain("www.cloudflare.com")
        r = session.get("https://www.cloudflare.com/robots.txt")
        print(r.http_version)
    ```

=== "Async"

    ```{.python .record-exclude-quic_async}
    import asyncio
    from niquests import AsyncSession


    async def main():
        async with AsyncSession() as session:
            session.quic_cache_layer.exclude_domain("www.cloudflare.com")
            r = await session.get("https://www.cloudflare.com/robots.txt")
            print(r.http_version)


    asyncio.run(main())
    ```

Register the exclusion before the first request so the cache ignores new Alt-Svc entries for that origin.

!!! note

    This isolates a server that advertises unusable HTTP/3 support instead of
    disabling HTTP/3 for the entire session.

## Increase the default Alt-Svc cache size

When a server advertises HTTP/3 over QUIC, the information is stored in a local,
thread-safe or task-safe in-memory cache.

That storage is limited to 12,288 entries by default, and you can override this
by passing a custom cache instance.

=== "Sync"

    ```{.python .record-quic-cache}
    import niquests
    from niquests.structures import QuicSharedCache

    cache = QuicSharedCache(max_size=128_000)
    with niquests.Session(quic_cache_layer=cache) as session:
        cache.add_domain("example.org")
        print(session.quic_cache_layer[("example.org", 443)])
    ```

=== "Async"

    ```{.python .record-quic-cache_async}
    import asyncio
    import niquests
    from niquests.structures import AsyncQuicSharedCache


    async def main():
        cache = AsyncQuicSharedCache(max_size=128_000)
        async with niquests.AsyncSession(quic_cache_layer=cache) as session:
            cache.add_domain("example.org")
            print(session.quic_cache_layer[("example.org", 443)])


    asyncio.run(main())
    ```

!!! note

    Passing `None` as the maximum size permits unbounded growth and can consume
    substantial memory.

A bounded cache evicts an entry when it needs space.

## Disable HTTP/1.1, HTTP/2, and/or HTTP/3

[Choose HTTP versions in the session builder](../tools/session.md) to generate a sync or async session.

Both session types allow all supported versions by default. Set the following constructor options to narrow negotiation. A request can fail if the peer or network cannot support the remaining versions.

| Allowed versions | Session arguments |
| --- | --- |
| HTTP/1.1 and HTTP/2 | `disable_http3=True` |
| HTTP/1.1 only | `disable_http2=True, disable_http3=True` |
| HTTP/2 only | `disable_http1=True, disable_http3=True` |
| HTTP/3 only | `disable_http1=True, disable_http2=True` |

=== "Sync"

    ```{.python .record-protocols}
    from niquests import Session

    url = "https://httpbingo.org/get"
    with Session(disable_http2=True, disable_http3=True) as session:
        print("HTTP/1.1", (session.get(url)).http_version)

    with Session(disable_http1=True, disable_http3=True) as session:
        print("HTTP/2", (session.get(url)).http_version)
    ```

=== "Async"

    ```{.python .record-protocols_async}
    import asyncio
    from niquests import AsyncSession


    async def main():
        url = "https://httpbingo.org/get"
        async with AsyncSession(disable_http2=True, disable_http3=True) as session:
            print("HTTP/1.1", (await session.get(url)).http_version)

        async with AsyncSession(disable_http1=True, disable_http3=True) as session:
            print("HTTP/2", (await session.get(url)).http_version)


    asyncio.run(main())
    ```

`multiplexed=True` controls when responses are resolved. It does not select an HTTP version.

## HTTP/2 with prior knowledge

For a known cleartext HTTP/2 (h2c) server, pass `disable_http1=True` and request its `http://` URL. The client starts with HTTP/2, so the server must support prior knowledge.

!!! warning

    Disabling HTTP/1.1 and HTTP/2 raises `RuntimeError` for non-HTTPS URLs.
    HTTP/3 runs over QUIC and requires TLS 1.3.

## Next steps

- [Check whether a site negotiates HTTP/3](../cookbook/http3-check.md)
- [Schedule lazy responses](multiplexing.md)
- [Measure connection timings](timings.md)
- [Multiplex requests without asyncio](../cookbook/multiplex.md)
- [Request and response API](../api/models.md)
