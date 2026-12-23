# Check whether a site negotiates HTTP/3

Ask Cloudflare for its robots file twice. The first response can advertise HTTP/3 through `Alt-Svc`, giving Niquests a chance to use QUIC on the next request.

=== "Sync"

    ```{.python .record-http3-check}
    from niquests import Session

    url = "https://www.cloudflare.com/robots.txt"
    with Session(timeout=15) as session:
        for attempt in (1, 2):
            response = session.get(url)
            response.raise_for_status()
            print("Request", attempt, response.conn_info.http_version.value)
            print("Alt-Svc", response.headers.get("Alt-Svc", "absent"))
            if response.http_version == 30:
                print("Connected over HTTP/3")
                break
    ```

=== "Async"

    ```{.python .record-http3-check_async}
    import asyncio
    from niquests import AsyncSession


    async def main():
        url = "https://www.cloudflare.com/robots.txt"
        async with AsyncSession(timeout=15) as session:
            for attempt in (1, 2):
                response = await session.get(url)
                response.raise_for_status()
                print("Request", attempt, response.conn_info.http_version.value)
                print("Alt-Svc", response.headers.get("Alt-Svc", "absent"))
                if response.http_version == 30:
                    print("Connected over HTTP/3")
                    break


    asyncio.run(main())
    ```

## Interpret the result

`HTTP/3.0` means the request actually used QUIC. An `h3` entry in `Alt-Svc` means the server advertises HTTP/3. You might see HTTP/3 on the first request if the client already knows about that endpoint.

If both requests use HTTP/2 or HTTP/1.1, the result is inconclusive. The network may block UDP, a proxy may handle the connection, or your runtime may lack HTTP/3 support.

[HTTP/3 negotiation](../guide/http3.md) · [Check runtime support](../tools/compatibility.md)
