# Transport adapters { #http-methods-and-adapters }

| What you need | Where to start |
| --- | --- |
| Set a header from the prepared request | [Use a `pre_request` hook](hooks.md#event-hooks) |
| Different retries or pool limits for one service | [Mount an adapter](#transport-adapters) |
| Service-specific HTTP behavior | [Extend an HTTP adapter](#extend-an-http-adapter) |
| A transport for a new URL scheme | [Implement a new URL scheme](#implement-a-new-url-scheme) |
| Control which IP addresses a connection can use | [Write a custom resolver](custom-resolvers.md) |

## Mount an adapter { #transport-adapters }

Mount a transport adapter when one service needs its own connection policy. Create an `HTTPAdapter` for `Session` or an `AsyncHTTPAdapter` for `AsyncSession` and register it with a URL prefix.

Here only requests under `https://httpbingo.org/` use the adapter with two retries. See [automatic retries](#example-automatic-retries) for finer control.

=== "Sync"

    ```{.python .record-mount}
    import niquests
    from niquests.adapters import HTTPAdapter

    with niquests.Session() as session:
        prefix = "https://httpbingo.org/"
        session.mount(prefix, HTTPAdapter(max_retries=2))
        r = session.get(prefix + "get")
        print(r.status_code)
    ```

=== "Async"

    ```{.python .record-mount_async}
    import asyncio
    import niquests
    from niquests.adapters import AsyncHTTPAdapter


    async def main():
        async with niquests.AsyncSession() as session:
            prefix = "https://httpbingo.org/"
            session.mount(prefix, AsyncHTTPAdapter(max_retries=2))
            r = await session.get(prefix + "get")
            print(r.status_code)


    asyncio.run(main())
    ```

Use `session.get_adapter(url)` to check which instance will handle a URL.
Niquests compares prefixes case-insensitively and uses the longest match.

!!! note

    A prefix such as
    `http://localhost` also matches `http://localhost.other.com` and
    `http://localhost@other.com`. End a complete hostname prefix with `/`.

### Example: specific TLS version

Use `TLSConfiguration` rather than replacing an adapter merely to
constrain modern TLS versions:

```{.python .record-tls-versions}
from niquests import Session, TLSConfiguration
from niquests.packages.urllib3.contrib.anytls import ssl

tls = TLSConfiguration(
    min_version=ssl.TLSVersion.TLSv1_2,
    max_version=ssl.TLSVersion.TLSv1_3,
)
with Session(tls_configuration=tls) as session:
    response = session.get("https://httpbingo.org/get")
    print(response.conn_info.tls_version.name)
```

### Example: automatic retries

By default, Niquests does not retry failed connections. However, it is possible
to implement automatic retries with a powerful array of features, including
backoff, through `RetryConfiguration`:

```{.python .record-retry-policy}
from niquests import RetryConfiguration, Session

retries = RetryConfiguration(
    total=3,
    backoff_factor=0.1,
    status_forcelist=[502, 503, 504],
    allowed_methods={'GET'},
)

with Session(retries=retries) as session:
    response = session.get("https://httpbingo.org/get")
    print(response.status_code)
```

## Extend an HTTP adapter

Use `session.headers` for a fixed value. What if an API expects a
[`Content-Digest`](https://www.rfc-editor.org/rfc/rfc9530.html#section-2)
that changes with each order?

By the time Niquests calls `add_headers`, it has serialized the order into
`request.body`. The adapter can hash those exact bytes without encoding the
JSON a second time. Change the quantity and compare the two digests echoed
by HTTPBingo.

!!! tip "You can also use a hook"

    A [`pre_request` hook](hooks.md#event-hooks) sees the same prepared body.
    If all you need is the digest, put the header logic in a callback and pass
    `hooks={"pre_request": add_digest}` to `session.post()`. Use `async def`
    for `AsyncSession`. A mounted adapter is useful when you want the URL prefix
    to select this behavior automatically.

=== "Sync"

    ```{.python .record-digest-adapter}
    from base64 import b64encode
    from hashlib import sha256

    from niquests import Session
    from niquests.adapters import HTTPAdapter


    class DigestAdapter(HTTPAdapter):
        def add_headers(self, request, **kwargs):
            super().add_headers(request, **kwargs)
            if not isinstance(request.body, bytes) or "Content-Encoding" in request.headers:
                return
            if "Content-Digest" not in request.headers:
                digest = sha256(request.body).digest()
                encoded = b64encode(digest).decode("ascii")
                request.headers["Content-Digest"] = f"sha-256=:{encoded}:"


    with Session(timeout=10) as session:
        prefix = "https://httpbingo.org/"
        session.mount(prefix, DigestAdapter(resolver=session.resolver))

        for quantity in (1, 2):
            order = {"item": "tea", "quantity": quantity}
            r = session.post(prefix + "post", json=order, allow_redirects=False)
            r.raise_for_status()
            print(f"Quantity {quantity}:", r.json()["headers"]["Content-Digest"][0])
    ```

=== "Async"

    ```{.python .record-digest-adapter_async}
    import asyncio
    from base64 import b64encode
    from hashlib import sha256

    from niquests import AsyncSession
    from niquests.adapters import AsyncHTTPAdapter


    class AsyncDigestAdapter(AsyncHTTPAdapter):
        def add_headers(self, request, **kwargs):
            super().add_headers(request, **kwargs)
            if not isinstance(request.body, bytes) or "Content-Encoding" in request.headers:
                return
            if "Content-Digest" not in request.headers:
                digest = sha256(request.body).digest()
                encoded = b64encode(digest).decode("ascii")
                request.headers["Content-Digest"] = f"sha-256=:{encoded}:"


    async def main():
        async with AsyncSession(timeout=10) as session:
            prefix = "https://httpbingo.org/"
            session.mount(prefix, AsyncDigestAdapter(resolver=session.resolver))

            for quantity in (1, 2):
                order = {"item": "tea", "quantity": quantity}
                r = await session.post(prefix + "post", json=order, allow_redirects=False)
                r.raise_for_status()
                print(f"Quantity {quantity}:", r.json()["headers"]["Content-Digest"][0])


    asyncio.run(main())
    ```

Both adapters call `add_headers` synchronously, including `AsyncHTTPAdapter`.
This example handles small byte bodies, preserves a caller-supplied digest
and skips content-encoded uploads. It never reads a file or consumes an
iterator. If a service requires a digest on every upload, handle those
cases explicitly before sending.

If you override `send`, forward `request` and all remaining arguments to
`super().send`. Await the result in an async adapter. Return the response
without reading its status or body so the caller can still defer or stream it.

!!! note "A mounted adapter owns its connection pools"

    Configure the adapter when you construct it. For example, pass
    `resolver=session.resolver` to keep a [custom DNS policy](custom-resolvers.md).
    Check the adapter's own pool limits, retries, protocol flags, TLS and revocation
    settings. Mount it before sending requests. The session closes its mounted
    adapters when the context ends.

## Implement a new URL scheme

Use `BaseAdapter` or `AsyncBaseAdapter` when you supply the transport yourself.
Here a template loader can fetch an embedded text asset with the same
`session.get()` interface it uses for HTTP. The `asset://` adapter looks up
exact URLs in a dictionary. It never interprets a URL as a filesystem path.

=== "Sync"

    ```{.python .record-asset-adapter}
    from io import BytesIO

    from niquests import Response, Session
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


    assets = {"asset://app/banner.txt": b"Welcome back!"}
    with Session() as session:
        session.mount("asset://", AssetAdapter(assets))
        response = session.get("asset://app/banner.txt")
        response.raise_for_status()
        print(response.text)
        print("Missing asset:", session.get("asset://app/missing.txt").status_code)
    ```

=== "Async"

    ```{.python .record-asset-adapter_async}
    import asyncio
    from io import BytesIO

    from niquests import AsyncResponse, AsyncSession
    from niquests.adapters import AsyncBaseAdapter


    class AsyncBody:
        def __init__(self, data):
            self.buffer = BytesIO(data)

        async def read(self, size=-1, **kwargs):
            return self.buffer.read(size)

        async def close(self):
            self.buffer.close()


    class AsyncAssetAdapter(AsyncBaseAdapter):
        def __init__(self, assets):
            super().__init__()
            self.assets = assets

        async def send(self, request, **kwargs):
            response = AsyncResponse()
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

            response.raw = AsyncBody(body)
            return response

        async def close(self):
            pass  # The caller owns the assets.


    async def main():
        assets = {"asset://app/banner.txt": b"Welcome back!"}
        async with AsyncSession() as session:
            session.mount("asset://", AsyncAssetAdapter(assets))
            response = await session.get("asset://app/banner.txt")
            response.raise_for_status()
            print(response.text)
            missing = await session.get("asset://app/missing.txt")
            print("Missing asset:", missing.status_code)


    asyncio.run(main())
    ```

### What the session expects

- **Send.** Accept a prepared request and transport options. Return a fresh `Response` or `AsyncResponse` with the original request, URL, status, headers and a readable `raw` body. The session runs response hooks and handles redirects.
- **Read.** Each request gets an independent reader. For async streams, both `raw.read()` and `raw.close()` must be awaitable. After a normal buffered `await session.get(...)`, read `response.text` directly.
- **Gather.** These responses are ready immediately, so the base class's no-op `gather` works. For deferred HTTP responses, keep the built-in HTTP adapter's implementation.
- **Close.** Release resources owned by your adapter. Use `async def close` for `AsyncBaseAdapter`. Keep cleanup safe to repeat if you mount the same instance under several prefixes.

If your goal is to exercise a local web application, pass [`app=`](testing.md)
to the session. Niquests already supplies WSGI and ASGI adapters.

## Next steps

- [Size a connection pool](pooling.md)
- [Verify a server certificate](certificates.md)
- [Adapter API](../api/adapters.md)
