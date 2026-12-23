# DNS resolution { #dns-and-happy-eyeballs }

A resolver turns a host name into candidate IP addresses. When it returns several addresses, [see how Happy Eyeballs chooses a connection](happy-eyeballs.md).

## Choose a resolver { #dns-resolution }

Niquests has built-in support for DNS over HTTPS, DNS over TLS, DNS over UDP,
and DNS over QUIC. Encrypted resolvers use the configured trust store for
certificate validation.

This feature uses the native urllib3.future implementation.
The security properties of a custom resolver depend on the chosen transport and
provider. DNSSEC validation is available when supported and enabled by the
resolver implementation and provider.

### Specify your own resolver

Each `Session` or `AsyncSession` can use its own resolver. This example uses Google Public DNS over HTTPS.

=== "Sync"

    ```{.python .record-dns}
    from niquests import Session

    url = "https://httpbingo.org/get"
    dns = "doh+google://"
    with Session(resolver=dns) as session:
        print("Looking up httpbingo.org")
        response = session.get(url)
        info = response.conn_info
        print("DNS", info.resolution_latency)
        print("Status", response.status_code)
    ```

=== "Async"

    ```{.python .record-dns_async}
    import asyncio
    from niquests import AsyncSession


    async def main():
        url = "https://httpbingo.org/get"
        dns = "doh+google://"
        async with AsyncSession(resolver=dns) as session:
            print("Looking up httpbingo.org")
            response = await session.get(url)
            info = response.conn_info
            print("DNS", info.resolution_latency)
            print("Status", response.status_code)


    asyncio.run(main())
    ```

Here, `httpbingo.org` is resolved using the configured provider.

!!! note

    By default, Niquests uses the system resolver.

The `resolver` argument also accepts public urllib3.future resolver
configuration objects. Use
`niquests.packages.urllib3.ResolverDescription`
with `Session` and
`AsyncResolverDescription` with
`AsyncSession` when you need to configure resolver fields programmatically.

To check the addresses a hostname resolves to before connecting, pass a
[custom resolver](custom-resolvers.md). The `NoPrivateIpResolver` example
rejects an entire answer if it contains a private address.

### Route lookups by hostname

Use the `hosts` query parameter to restrict a resolver to specific names.
For example, both `Session` and `AsyncSession` accept this list as `resolver=resolvers`.

```{.python .record-resolver-scopes}
from niquests import Session

resolvers = [
    "system://default?hosts=example.org,*.example.org",
    "doh+google://",
]
with Session(resolver=resolvers) as session:
    for url in ["https://example.org/", "https://httpbingo.org/get"]:
        r = session.get(url)
        print(r.url, r.status_code)
```

The system resolver handles `example.org` and names such as `api.example.org`.
List the bare domain separately because the wildcard only matches a single
subdomain label. Google DNS over HTTPS handles other names. If a name matches
one or more restricted resolvers, only those resolvers are tried for it.

[Try the sync and async examples](../cookbook/dns-routing.md).

### Use multiple resolvers

For redundancy, give both resolvers the same scope. Here both are unrestricted.

=== "Sync"

    ```{.python .record-dns-list}
    from niquests import Session

    with Session(resolver=["doh+google://", "doh+cloudflare://"]) as s:
        resp = s.get("https://httpbingo.org/get")
        print(resp.status_code)
    ```

=== "Async"

    ```{.python .record-dns-list_async}
    import asyncio
    from niquests import AsyncSession


    async def main():
        async with AsyncSession(resolver=["doh+google://", "doh+cloudflare://"]) as s:
            resp = await s.get("https://httpbingo.org/get")
            print(resp.status_code)


    asyncio.run(main())
    ```

An isolated lookup starts with Google. If it cannot supply an answer,
the next resolver can be tried. Concurrent lookups can start with
different resolvers in the list.

### Supported DNS URLs

Niquests supports a wide range of DNS protocols. Here are a few examples:

| Resolver URL | Service |
| --- | --- |
| `doh+google://` | Google DNS over HTTPS |
| `dot+google://` | Google DNS over TLS |
| `doh+cloudflare://` | Cloudflare DNS over HTTPS |
| `doq+adguard://` | AdGuard DNS over QUIC |
| `dou://1.1.1.1` | DNS over UDP |
| `dou://1.1.1.1:8853` | DNS over UDP on a custom port |
| `doh://my-resolver.tld` | DNS over HTTPS on a custom server |

!!! note

    Learn more by looking at the **urllib3.future** documentation: https://urllib3future.readthedocs.io/en/latest/advanced-usage.html#using-a-custom-dns-resolver

### Set DNS via the environment

You can set the `NIQUESTS_DNS_URL` environment variable to the desired
resolver. It is used by every session **that does not explicitly specify a
resolver.**

Example:

```sh
export NIQUESTS_DNS_URL="doh+google://"
```

### Disable DNS certificate verification

Resolver TLS settings and server TLS settings are independent. Changing `verify` on an HTTP request leaves verification of the DNS provider unchanged. For an isolated test resolver, the resolver URL can include `verify=false`. Keep certificate verification enabled for public resolvers.

### Timeouts

You may set a specific timeout for domain name resolution by appending `?timeout=1` to the resolver configuration.

=== "Sync"

    ```{.python .record-dns-timeout}
    from niquests import Session

    with Session(resolver="doh+google://default/?timeout=1") as s:
        resp = s.get("https://httpbingo.org/get")
        print(resp.status_code)
    ```

=== "Async"

    ```{.python .record-dns-timeout_async}
    import asyncio
    from niquests import AsyncSession


    async def main():
        async with AsyncSession(resolver="doh+google://default/?timeout=1") as s:
            resp = await s.get("https://httpbingo.org/get")
            print(resp.status_code)


    asyncio.run(main())
    ```

This sets a one-second timeout for the resolver. The HTTP request has its own timeout.

## Next steps

- [Choose a DNS resolver in the session builder](../tools/session.md?section=dns)
- [Choose a resolver per service](../cookbook/dns-routing.md)
- [Race IPv4 and IPv6](happy-eyeballs.md)
- [Check ECH negotiation](ech.md)
- [Follow a request step by step](../tools/lifecycle.md)
- [Session API](../api/sessions.md)
