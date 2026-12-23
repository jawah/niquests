# Write a custom DNS resolver

Suppose your service fetches previews from approved public websites. You want
to reject a hostname if any of its addresses point inside your network. Pass a
resolver instance to Niquests so the transport uses the exact addresses you
checked. A separate lookup before `session.get()` could return a different answer.

If you only need to choose which DNS server handles each name, use the built-in
[`hosts` routing rules](dns.md#route-lookups-by-hostname).

## Reject private addresses

This `NoPrivateIpResolver` example uses the operating system's resolver. Try it
with `localhost`. The lookup succeeds, then the policy rejects the loopback
address before the client opens a connection. You don't need a running server.

=== "Sync"

    ```{.python .record-public-resolver}
    from ipaddress import ip_address

    from niquests import Session
    from niquests.packages.urllib3.contrib.resolver.system import SystemResolver


    class BlockedAddress(ValueError):
        pass


    def check_addresses(records):
        for _, _, _, _, sockaddr in records:
            ip = ip_address(sockaddr[0])
            if ip.version == 6 and ip.ipv4_mapped is not None:
                ip = ip.ipv4_mapped
            if (
                not ip.is_global
                or ip.is_multicast
                or ip.is_reserved
                or (ip.version == 6 and ip.is_site_local)
            ):
                raise BlockedAddress("Destination outside the public address policy")
        return records


    class NoPrivateIpResolver(SystemResolver):
        def getaddrinfo(self, *args, **kwargs):
            records = super().getaddrinfo(*args, **kwargs)
            return check_addresses(records)


    with Session(resolver=NoPrivateIpResolver()) as session:
        session.trust_env = False  # Direct connection for this local test.
        try:
            session.get("https://localhost/", allow_redirects=False, timeout=3)
        except BlockedAddress as exc:
            print("Blocked localhost:", exc)
        else:
            raise AssertionError("Expected the resolver to reject loopback")
    ```

=== "Async"

    ```{.python .record-public-resolver_async}
    import asyncio
    from ipaddress import ip_address

    from niquests import AsyncSession
    from niquests.packages.urllib3.contrib.resolver._async.system import (
        SystemResolver as AsyncSystemResolver,
    )


    class BlockedAddress(ValueError):
        pass


    def check_addresses(records):
        for _, _, _, _, sockaddr in records:
            ip = ip_address(sockaddr[0])
            if ip.version == 6 and ip.ipv4_mapped is not None:
                ip = ip.ipv4_mapped
            if (
                not ip.is_global
                or ip.is_multicast
                or ip.is_reserved
                or (ip.version == 6 and ip.is_site_local)
            ):
                raise BlockedAddress("Destination outside the public address policy")
        return records


    class AsyncNoPrivateIpResolver(AsyncSystemResolver):
        async def getaddrinfo(self, *args, **kwargs):
            records = await super().getaddrinfo(*args, **kwargs)
            return check_addresses(records)


    async def main():
        async with AsyncSession(resolver=AsyncNoPrivateIpResolver()) as session:
            session.trust_env = False  # Direct connection for this local test.
            try:
                await session.get("https://localhost/", allow_redirects=False, timeout=3)
            except BlockedAddress as exc:
                print("Blocked localhost:", exc)
            else:
                raise AssertionError("Expected the resolver to reject loopback")


    asyncio.run(main())
    ```

### How the filter works

1. Override `getaddrinfo` on urllib3.future's `SystemResolver`. Use the async implementation with `AsyncSession` and await the parent method. Forward all arguments so Niquests can request the appropriate address family and socket type.
2. Inspect every candidate. In each [`getaddrinfo` record](https://docs.python.org/3/library/socket.html#socket.getaddrinfo), `sockaddr[0]` holds the IP address. Normalize IPv4-mapped IPv6 addresses before applying the same policy to both families.
3. Reject the whole answer if any candidate fails. For accepted answers, return the original records with their ports, order and IPv6 scope IDs intact. This lets [Happy Eyeballs](happy-eyeballs.md) choose among the checked addresses.

The example uses [`ipaddress`](https://docs.python.org/3/library/ipaddress.html#ipaddress.IPv4Address.is_global)
to exclude non-global addresses, including shared address space. It also excludes
multicast, reserved and IPv6 site-local addresses. Python 3.13 corrected several
address classifications. Test on the Python versions you deploy.

## Where the policy applies

!!! warning "Preventing server-side request forgery (SSRF)"

    A DNS filter alone cannot authorize a URL. Choose allowed schemes, hosts and
    ports before sending a request. Prefer fixed destinations with user input in
    `params=`. Keep redirects off or validate each new destination before following
    it. Enforce outbound network restrictions too. See the [OWASP SSRF prevention guide](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html).

- **Direct connections.** The filter sees addresses returned by this resolver. A [proxy](proxies.md) may resolve the destination itself. The example disables environment settings to keep its local test direct. Preserve required proxies and trust roots in production and enforce policy at the proxy.
- **Connection reuse.** Reusing an open connection can skip DNS. Use separate sessions for different policies. Keep authentication, cookies and client certificates out of a client that fetches external content.
- **Custom transports.** A mounted HTTP adapter has its own pool. Pass the same resolver to the adapter when it should use this policy. In a browser, DNS belongs to the browser.

## Implement a different lookup

To supply addresses from a service registry, start with the same method signature
and return standard socket records. For a resolver with its own resources, implement
the `BaseResolver` or `AsyncBaseResolver` lifecycle, including availability, recycling
and cleanup. Niquests owns resolvers it constructs from URLs. When you pass an
instance, close it after the last session using it exits. Use `await resolver.close()`
for an async resolver. The system resolvers above have no resources to release.

## Next steps

- [Choose a DNS provider](dns.md)
- [Extend a transport adapter](adapters.md)
- [Control redirects](redirects.md)
- [Resolver API types](../api/typing.md#niquests.typing.ResolverType)
