# Choose a DNS resolver for each service

Keep selected names on the system resolver and use DNS over HTTPS for everything else. This is useful when your operating system knows how to resolve internal services on a VPN. Here we use two public hosts so you can run the example anywhere.

=== "Sync"

    ```{.python .record-dns-routing}
    from niquests import Session

    resolvers = [
        "system://default?hosts=www.cloudflare.com",
        "doh+google://",
    ]

    with Session(resolver=resolvers, timeout=15) as session:
        for url in ("https://httpbingo.org/get", "https://www.cloudflare.com/robots.txt"):
            response = session.get(url)
            response.raise_for_status()
            print(response.status_code, response.url)
    ```

=== "Async"

    ```{.python .record-dns-routing_async}
    import asyncio
    from niquests import AsyncSession


    async def main():
        resolvers = [
            "system://default?hosts=www.cloudflare.com",
            "doh+google://",
        ]

        async with AsyncSession(resolver=resolvers, timeout=15) as session:
            responses = await asyncio.gather(
                session.get("https://httpbingo.org/get"),
                session.get("https://www.cloudflare.com/robots.txt"),
            )
            for response in responses:
                response.raise_for_status()
                print(response.status_code, response.url)


    asyncio.run(main())
    ```

## How Niquests chooses

- `www.cloudflare.com` matches the system resolver's `hosts` setting. If that lookup fails, Niquests won't retry the name through Google.
- `httpbingo.org` has no matching rule, so Niquests uses Google DNS over HTTPS.
- A redirect to a new hostname uses the rules for that hostname whenever a new lookup is needed.

The output shows each HTTP status and final URL. A proxy that resolves names remotely can bypass local DNS selection. To adapt this for a private domain, include both the domain and its subdomains, for example `system://default?hosts=internal.example,*.internal.example`.

[Configure DNS](../guide/dns.md) · [Inspect network timings](diagnose.md)
