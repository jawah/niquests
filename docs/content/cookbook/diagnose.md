# Diagnose a slow HTTP request

Check how much time connection setup takes when you first call an API. Repeat the request in the same session to see what changes.

=== "Sync"

    ```{.python .record-diagnose}
    from niquests import Session

    with Session(disable_http3=True, timeout=15) as session:
        for number in (1, 2):
            response = session.get("https://httpbingo.org/get")
            response.raise_for_status()
            info = response.conn_info
            print("Request", number)
            print("  DNS", info.resolution_latency)
            print("  TCP", info.established_latency)
            print("  TLS", info.tls_handshake_latency)
            print("  Response", response.elapsed)
    ```

=== "Async"

    ```{.python .record-diagnose_async}
    import asyncio
    from niquests import AsyncSession


    async def main():
        async with AsyncSession(disable_http3=True, timeout=15) as session:
            for number in (1, 2):
                response = await session.get("https://httpbingo.org/get")
                response.raise_for_status()
                info = response.conn_info
                print("Request", number)
                print("  DNS", info.resolution_latency)
                print("  TCP", info.established_latency)
                print("  TLS", info.tls_handshake_latency)
                print("  Response", response.elapsed)


    asyncio.run(main())
    ```

## Read the measurements

You’ll see two groups of timings. The first request usually includes DNS resolution, connection setup and a TLS handshake. If the second request reuses the connection, a setup measurement may be zero or unavailable. Servers can close connections between calls.

`response.elapsed` measures the time until a response is available. The measurements can overlap, so adding them together can be misleading. This example disables HTTP/3 to make the TCP and TLS steps easier to see.

[Follow the request lifecycle](../tools/lifecycle.md) · [Network timings](../guide/timings.md) · [Reuse connections](../guide/pooling.md)
