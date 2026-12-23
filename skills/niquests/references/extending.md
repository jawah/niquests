# Extend Niquests

Choose the smallest change that preserves the client's behavior.

| Need | Extension point |
| --- | --- |
| Route DNS by name, set TLS or change pool capacity | [Session options](sessions.md) and [resolver URLs](transport.md) |
| Inspect or restrict the candidate IP addresses | Override the resolver's `getaddrinfo` |
| Observe a request or apply authentication | [Hooks](policy.md) or an auth handler |
| Customize HTTP for one service | Subclass `HTTPAdapter` or `AsyncHTTPAdapter` |
| Handle a new URL scheme locally | Implement `BaseAdapter` or `AsyncBaseAdapter` |
| Call an application in process | [Use the built-in WSGI or ASGI adapter](testing.md) |

## Filter DNS answers

Use the resolver the transport actually calls. A separate DNS lookup before `get` can disagree with the address used for the connection. In this example a single disallowed address rejects the whole answer. Keep the original socket records and ordering when accepting it.

```python
from ipaddress import ip_address

from niquests.packages.urllib3.contrib.resolver.system import SystemResolver
from niquests.packages.urllib3.contrib.resolver._async.system import (
    SystemResolver as AsyncSystemResolver,
)


class BlockedAddress(ConnectionRefusedError):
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


class AsyncNoPrivateIpResolver(AsyncSystemResolver):
    async def getaddrinfo(self, *args, **kwargs):
        records = await super().getaddrinfo(*args, **kwargs)
        return check_addresses(records)
```

Pass a single instance as `Session(resolver=NoPrivateIpResolver())` or `AsyncSession(resolver=AsyncNoPrivateIpResolver())`. Forward all arguments, including transport-specific keywords. The caller owns an injected resolver. Close it after all sessions using it finish, awaiting async cleanup. These system resolvers have no resources to release.

For [SSRF prevention](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html), start with [trusted origins and credential isolation](policy.md). Restrict schemes, hosts and ports. Use `allow_redirects=False` or validate every hop. Enforce egress rules at the network and any proxy doing remote DNS. Reused connections may skip lookup. Create a fresh session for a different policy. A browser controls its own DNS.

Test with a local server that counts requests. Verify rejection before HTTP, mixed public/private answers, both address families and IPv4-mapped IPv6. Check allowed addresses on each supported Python version because [address classifications](https://docs.python.org/3/library/ipaddress.html#ipaddress.IPv4Address.is_global) change. See the [complete resolver examples](https://niquests.readthedocs.io/en/latest/guide/custom-resolvers/).

## Customize HTTP for one service

Use `session.headers` for fixed values. For a header derived from the prepared body, prefer a [`pre_request` hook](policy.md#observe-without-changing-the-result) on the request or session. Use `async def` for `AsyncSession`. Mount an adapter when a URL prefix should select the behavior automatically.

Either approach can compute [`Content-Digest`](https://www.rfc-editor.org/rfc/rfc9530.html#section-2) from the prepared bytes. Re-encoding the input could produce different JSON. This example skips streams and content-encoded bodies.

```python
from base64 import b64encode
from hashlib import sha256

from niquests.adapters import AsyncHTTPAdapter, HTTPAdapter


class DigestAdapter(HTTPAdapter):
    def add_headers(self, request, **kwargs):
        super().add_headers(request, **kwargs)
        if not isinstance(request.body, bytes) or "Content-Encoding" in request.headers:
            return
        if "Content-Digest" not in request.headers:
            digest = sha256(request.body).digest()
            encoded = b64encode(digest).decode("ascii")
            request.headers["Content-Digest"] = f"sha-256=:{encoded}:"


class AsyncDigestAdapter(AsyncHTTPAdapter):
    def add_headers(self, request, **kwargs):
        super().add_headers(request, **kwargs)
        if not isinstance(request.body, bytes) or "Content-Encoding" in request.headers:
            return
        if "Content-Digest" not in request.headers:
            digest = sha256(request.body).digest()
            encoded = b64encode(digest).decode("ascii")
            request.headers["Content-Digest"] = f"sha-256=:{encoded}:"
```

- Mount before the first call, for example `s.mount("https://api.example/", DigestAdapter(resolver=s.resolver))`. The longest case-insensitive prefix wins. Check `s.get_adapter(url)` for the intended route and a neighboring route. Prefix matching is routing only.
- An adapter owns pools and constructor options. Forward the intended resolver, TLS configuration, revocation policy, pool limits, retries and protocol settings as needed. A separately created adapter starts with its own defaults.
- Both `add_headers` methods are synchronous. Keep work small and preserve explicit values. If a digest is mandatory, reject unsupported bodies before sending. Disable automatic redirects when changing the body could leave a stale digest.
- Override `send` only if a narrower method won't work. Delegate with `super().send(request, **kwargs)` and await it on async adapters. Preserve callbacks and multiplexing. Reading the result can force lazy resolution or consume a stream. Delegate cleanup to the parent if extending `close`.

## Supply a transport

For a read-only `asset://` scheme, mount `AssetAdapter({"asset://app/banner.txt": b"Welcome"})` on `"asset://"`. This handles exact keys and has no filesystem or network access.

```python
from io import BytesIO

from niquests import Response
from niquests.adapters import BaseAdapter


class AssetAdapter(BaseAdapter):
    def __init__(self, assets):
        super().__init__()
        self.assets = assets

    def send(self, request, **kwargs):
        response = Response()
        response.request = request
        response.url = request.url
        response.connection = self
        response.headers["Content-Type"] = "text/plain; charset=utf-8"
        response.encoding = "utf-8"

        if request.method != "GET":
            response.headers["Allow"] = "GET"
            response.status_code, body = 405, b"Method not allowed"
        elif request.url not in self.assets:
            response.status_code, body = 404, b"Asset not found"
        else:
            response.status_code, body = 200, self.assets[request.url]

        response.raw = BytesIO(body)
        return response

    def close(self):
        pass  # The caller owns the assets.
```

Provide a fresh readable `raw` body even for error responses. For `AsyncBaseAdapter`, implement async `send` and `close`, return `AsyncResponse` and provide an awaitable reader supporting `read(size, decode_content=True)` and `close()`. See the [complete adapter examples](https://niquests.readthedocs.io/en/latest/guide/adapters/#implement-a-new-url-scheme).

An eager transport can inherit the no-op `gather`. Keep lazy HTTP handling in the built-in adapters. Exercise the mounted session with a normal response, a missing resource, unsupported methods and closing an unread stream. Confirm the session closes resources the adapter owns.
