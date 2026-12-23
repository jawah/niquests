# Happy Eyeballs { #fast-fallback }

When a host has both IPv4 and IPv6 addresses, waiting for an unreachable address can slow down the first request. Happy Eyeballs lets the client try another address while the first connection is still pending.

<div class="guide-diagram" data-chart="race" markdown="1">

**From one DNS answer to a connection**

- **One at a time** In this example, DNS returns IPv6 and IPv4 addresses. The first connection attempt stalls, delaying the second.
- **Happy Eyeballs** Niquests tries another address while the first attempt is pending. Here IPv4 connects first. Either address family can win.

</div>

## Race connection attempts { #happy-eyeballs }

*Added in 3.5.5.*

Set `happy_eyeballs=True` on a session to enable fast fallback. This example prints the address of the connection that won. The result depends on the network.

=== "Sync"

    ```{.python .record-happy-eyeballs}
    import niquests

    with niquests.Session(happy_eyeballs=True, timeout=5) as s:
        response = s.get("https://www.cloudflare.com/robots.txt")
        print(response.status_code, response.conn_info.destination_address[0])
    ```

=== "Async"

    ```{.python .record-happy-eyeballs_async}
    import asyncio
    import niquests


    async def main():
        async with niquests.AsyncSession(happy_eyeballs=True, timeout=5) as s:
            response = await s.get("https://www.cloudflare.com/robots.txt")
            print(response.status_code, response.conn_info.destination_address[0])


    asyncio.run(main())
    ```

The feature is off by default. It also works when DNS returns multiple addresses of the same family. Pass an integer to control how many candidates Niquests tries concurrently. OCSP requests use the same setting.

See [Happy Eyeballs in urllib3.future](https://urllib3future.readthedocs.io/en/latest/advanced-usage.html#happy-eyeballs) for details.

## Next steps

- [Bind a source address](interfaces.md)
- [Choose a DNS resolver](dns.md)
- [Measure connection timings](timings.md)
- [Session API](../api/sessions.md)
