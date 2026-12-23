# Migrate to Niquests

Choose your Python HTTP client to compare the same request in both libraries. Check the defaults that change, then copy a migration plan for your coding agent.

<div class="migration-tools">
  <nav aria-label="Migrate from" class="client-picker">
    <a href="#httpx" id="pick-httpx"><span><img src="../assets/clients/httpx.png" alt=""></span>HTTPX</a>
    <a href="#aiohttp" id="pick-aiohttp"><span><img src="../assets/clients/aiohttp.svg" alt=""></span>aiohttp</a>
    <a href="#requests" id="pick-requests"><span><img src="../assets/clients/requests.png" alt=""></span>Requests</a>
  </nav>
</div>

<section class="migration-path" id="httpx" markdown="1">

## Migrate from HTTPX { #httpx-to-niquests-guide }

If you’re looking for an HTTPX alternative with HTTP/3, you can keep both your sync and async interfaces. Start with one endpoint. Compare redirects first, since Niquests follows them by default on GET requests.

| HTTPX | Niquests |
| --- | --- |
| `httpx.Client` · `httpx.AsyncClient` | `niquests.Session` · `niquests.AsyncSession` |
| `client.get(url)` with default redirects | `session.get(url, allow_redirects=False)` |
| `content=payload` | `data=payload` for raw bytes or text |
| `response.is_success` | `200 <= response.status_code < 300` |
| `response.iter_bytes()` | `response.iter_content()` with `stream=True` |

### Reuse a client { #clientsession-instances }

Replace `httpx.Client` with `niquests.Session` and `httpx.AsyncClient` with `niquests.AsyncSession`. Keep one client open across requests to reuse connections. Check the [Session constructor](../api/sessions.md#niquests.Session) before copying client options.

=== "HTTPX"

    ```{.python .record-httpx-client}
    import httpx

    base = "https://httpbingo.org"
    params = {"lang": "en"}
    with httpx.Client(
        base_url=base, params=params
    ) as client:
        for path in ["/get", "/anything"]:
            r = client.get(path)
            print(r.status_code, r.url)
    ```

=== "Niquests"

    ```{.python .play}
    import niquests

    base = "https://httpbingo.org"
    params = {"lang": "en"}
    with niquests.Session(
        base_url=base, params=params
    ) as client:
        for path in ["/get", "/anything"]:
            r = client.get(path, allow_redirects=False)
            print(r.status_code, r.url)
    ```

### Redirects

HTTPX leaves redirects to the caller unless you enable `follow_redirects`. Niquests follows redirects by default for GET requests. To keep HTTPX’s default behavior, pass `allow_redirects=False`.

=== "HTTPX"

    ```{.python .record-httpx-follow}
    import httpx

    url = "https://httpbingo.org/redirect/1"
    with httpx.Client() as client:
        first = client.get(url)
        print(first.status_code, first.headers["Location"])
        final = client.get(url, follow_redirects=True)
        print(final.status_code, final.url)
    ```

=== "Niquests"

    ```{.python .record-niquests-redirects}
    import niquests

    url = "https://httpbingo.org/redirect/1"
    with niquests.Session() as client:
        first = client.get(url, allow_redirects=False)
        print(first.status_code, first.headers["Location"])
        final = client.get(url)
        print(final.status_code, final.url)
    ```

To raise `TooManyRedirects` if a request follows a redirect, set the session limit to zero.

=== "HTTPX"

    ```{.python .record-httpx-limit}
    import httpx

    url = "https://httpbingo.org/redirect/1"
    with httpx.Client(max_redirects=0) as client:
        try:
            client.get(url, follow_redirects=True)
        except httpx.TooManyRedirects:
            print("Redirect blocked")
    ```

=== "Niquests"

    ```{.python .record-redirect-limit}
    import niquests

    url = "https://httpbingo.org/redirect/1"
    with niquests.Session() as client:
        client.max_redirects = 0
        try:
            client.get(url)
        except niquests.TooManyRedirects:
            print("Redirect blocked")
    ```

### Response URLs

HTTPX returns a `URL` object. Niquests returns a string, so you can use `response.url` directly.

### Inspect the next request { #determining-the-next-redirect-request }

Replace HTTPX’s `response.next_request` with `response.next`. With automatic redirects disabled, you can inspect the next prepared request before deciding whether to send it.

=== "HTTPX"

    ```{.python .record-httpx-next}
    import httpx

    url = "https://httpbingo.org/redirect/1"
    with httpx.Client() as client:
        r = client.get(url)
        if r.next_request is not None:
            print(r.next_request.method, r.next_request.url)
    ```

=== "Niquests"

    ```{.python .record-next-request}
    import niquests

    url = "https://httpbingo.org/redirect/1"
    with niquests.Session() as client:
        r = client.get(url, allow_redirects=False)
        if r.next is not None:
            print(r.next.method, r.next.url)
    ```

### Raw bodies and form data { #raw-request-content-vs-form-data }

Pass HTTPX’s `content=` as `data=` for bytes or text. Keep `data=` for form fields and `json=` for JSON.

=== "HTTPX"

    ```{.python .record-httpx-body}
    import httpx

    url = "https://httpbingo.org/post"
    headers = {"Content-Type": "text/plain"}
    with httpx.Client() as client:
        raw = client.post(
            url, content=b"raw bytes", headers=headers
        )
        form = client.post(url, data={"field": "value"})
        print(raw.json()["data"])
        print(form.json()["form"])
    ```

=== "Niquests"

    ```{.python .play}
    import niquests

    url = "https://httpbingo.org/post"
    headers = {"Content-Type": "text/plain"}
    with niquests.Session() as client:
        raw = client.post(
            url, data=b"raw bytes", headers=headers
        )
        form = client.post(url, data={"field": "value"})
        print(raw.json()["data"])
        print(form.json()["form"])
    ```

### File uploads

Both clients accept `files={"file": file}`. Open the file in binary mode. See [multipart uploads](../guide/bodies.md#post-a-multipart-encoded-file) for examples with a filename, media type and custom headers.

### Content encoding

Both clients encode string bodies as UTF-8 by default. Write `niquests.post(url, data="ñ")` in place of `httpx.post(url, content="ñ")`.

### Cookies

Like `httpx.Client(cookies=...)`, `Session(cookies=...)` sets persistent cookies. You can also add cookies for one request.

=== "HTTPX"

    ```{.python .record-httpx-jar}
    import httpx

    url = "https://httpbingo.org/cookies"
    cookies = {"theme": "dark"}
    with httpx.Client(cookies=cookies) as client:
        req = client.build_request(
            "GET", url, cookies={"language": "en"}
        )
        print(client.send(req).json())
        print(client.get(url).json())
    ```

=== "Niquests"

    ```{.python .record-niquests-cookies}
    import niquests

    url = "https://httpbingo.org/cookies"
    cookies = {"theme": "dark"}
    with niquests.Session(cookies=cookies) as client:
        r = client.get(
            url, cookies={"language": "en"}
        )
        print(r.json())
        print(client.get(url).json())
    ```

### Status code constants { #status-codes-constants }

Use `niquests.codes.not_found` for HTTPX’s `codes.NOT_FOUND`.

=== "HTTPX"

    ```{.python .record-httpx-status}
    import httpx

    url = "https://httpbingo.org/status/404"
    r = httpx.get(url)
    if r.status_code == httpx.codes.NOT_FOUND:
        print("Resource not found")
    ```

=== "Niquests"

    ```{.python .play}
    import niquests

    url = "https://httpbingo.org/status/404"
    r = niquests.get(url)
    if r.status_code == niquests.codes.not_found:
        print("Resource not found")
    ```

### Streaming responses

Replace `httpx.stream("GET", url)` with `niquests.get(url, stream=True)`. Read decoded bytes with `iter_content()` in place of `iter_bytes()`. Both clients have `iter_lines()`.

=== "HTTPX"

    ```{.python .record-httpx-stream}
    import httpx

    url = "https://httpbingo.org/bytes/4096"
    with httpx.stream("GET", url) as r:
        r.raise_for_status()
        chunks = r.iter_bytes(1024)
        print(sum(len(chunk) for chunk in chunks))
    ```

=== "Niquests"

    ```{.python .play}
    import niquests

    url = "https://httpbingo.org/bytes/4096"
    with niquests.get(url, stream=True) as r:
        r.raise_for_status()
        chunks = r.iter_content(1024)
        print(sum(len(chunk) for chunk in chunks))
    ```

### Timeouts

Niquests defaults to 30 seconds for GET, HEAD and OPTIONS, and 120 seconds for POST, PUT, DELETE, PATCH and QUERY. To set a session default, pass a number or a pair of connect and read timeouts.

=== "HTTPX"

    ```{.python .record-httpx-timeout}
    import httpx

    url = "https://httpbingo.org/get"
    timeout = httpx.Timeout(60, connect=10)
    with httpx.Client(timeout=timeout) as client:
        print(client.get(url).status_code)
    ```

=== "Niquests"

    ```{.python .record-request-timeout}
    import niquests

    url = "https://httpbingo.org/get"
    timeout = (10, 60)
    with niquests.Session(timeout=timeout) as client:
        print(client.get(url).status_code)
    ```

Here the client allows ten seconds to connect and sixty seconds between reads. Preserve any separate HTTPX write deadline or pool wait limit at the application level. See [timeouts and errors](../guide/errors.md) for per-request overrides.

### Proxies and mounts { #proxies-mounts }

For a proxy, pass `proxies={"https": "http://proxy.example:3128"}` to `Session` or to a request. Keys select the destination scheme. For HTTPX transport mounts, use [session.mount()](../guide/adapters.md) with a URL prefix and a Niquests adapter.

### SSL configuration

Set `Session(verify="/path/to/ca.pem")` for a custom CA bundle. Niquests also accepts `verify=` on individual requests. See [certificate verification](../guide/certificates.md).

### DELETE with a body { #request-bodies-on-body-less-methods }

Use `niquests.delete(url, data=body)` in place of `httpx.request("DELETE", url, content=body)`. The generic `niquests.request` method works too.

=== "HTTPX"

    ```{.python .record-httpx-delete}
    import httpx

    url = "https://httpbingo.org/delete"
    headers = {"Content-Type": "text/plain"}
    r = httpx.request(
        "DELETE", url, content="item=42", headers=headers
    )
    print(r.json()["method"], r.json()["data"])
    ```

=== "Niquests"

    ```{.python .play}
    import niquests

    url = "https://httpbingo.org/delete"
    headers = {"Content-Type": "text/plain"}
    r = niquests.delete(
        url, data="item=42", headers=headers
    )
    print(r.json()["method"], r.json()["data"])
    ```

!!! warning

    Only send a body with DELETE when the server explicitly supports it.

### Success checks

Use `200 <= response.status_code < 300` to keep HTTPX’s `response.is_success` behavior. Niquests’ `response.ok` also accepts redirects. Niquests raises `niquests.HTTPError` on 4xx and 5xx responses when you call `raise_for_status()`. Check redirects explicitly if you previously caught `httpx.HTTPStatusError` for them.

### Prepared requests

Use `session.prepare_request()` for HTTPX’s `client.build_request()`. This applies session defaults such as headers and query parameters.

=== "HTTPX"

    ```{.python .record-httpx-prepare}
    import httpx

    url = "https://httpbingo.org/get"
    params = {"lang": "en"}
    with httpx.Client(params=params) as client:
        req = client.build_request("GET", url)
        print(req.method, req.url)
    ```

=== "Niquests"

    ```{.python .play}
    import niquests

    url = "https://httpbingo.org/get"
    params = {"lang": "en"}
    with niquests.Session(params=params) as client:
        req = niquests.Request("GET", url)
        ready = client.prepare_request(req)
        print(ready.method, ready.url)
    ```

### Replace the HTTP/2 flag { #http2 }

Niquests can negotiate HTTP/2 and HTTP/3 automatically. To restrict a session to HTTP/1.1, disable both newer protocols.

=== "HTTPX"

    ```{.python .record-httpx-http1}
    import httpx

    url = "https://httpbingo.org/get"
    with httpx.Client(
        http1=True, http2=False
    ) as client:
        r = client.get(url)
        print(r.http_version)  # HTTP/1.1
    ```

=== "Niquests"

    ```{.python .record-http1}
    import niquests

    url = "https://httpbingo.org/get"
    with niquests.Session(
        disable_http2=True, disable_http3=True
    ) as client:
        r = client.get(url)
        print(r.http_version)  # 11
    ```

### Async

Niquests uses asyncio. Check the event loop before porting an application that uses Trio. Replace `httpx.AsyncClient` with `niquests.AsyncSession`. The [async guide](../guide/async.md) shows how to share a session across concurrent requests.

=== "HTTPX"

    ```{.python .record-httpx-async}
    import asyncio
    import httpx

    async def fetch():
        async with httpx.AsyncClient() as client:
            r = await client.get("https://httpbingo.org/get")
            print(r.status_code)

    asyncio.run(fetch())
    ```

=== "Niquests"

    ```{.python .play}
    import asyncio
    import niquests

    async def fetch():
        async with niquests.AsyncSession() as client:
            r = await client.get("https://httpbingo.org/get")
            print(r.status_code)

    asyncio.run(fetch())
    ```

### Mocking & testing

For RESPX-style route matching, see [niquests-mock](../extensions/testing.md). To exercise a local app directly, see [ASGI/WSGI testing](#asgiwsgi-testing).

### Caching

For a persistent HTTP cache, replace HTTPX and Hishel with [niquests-cache](../extensions/cache.md). Its `CachedSession` and `AsyncCachedSession` support the corresponding Niquests APIs.

### Networking layer

HTTPX uses HTTPCore. Niquests uses urllib3-future. Check code that relies on HTTPX transports or inspects low-level connection objects.

### Query parameters & form data

To repeat a query parameter, pass a list of pairs or a dictionary with a list of values. Niquests drops parameters whose value is `None`. Use an empty string to keep a parameter with an empty value.

=== "HTTPX"

    ```{.python .record-httpx-query}
    import httpx

    url = "https://httpbingo.org/get"
    params = [("a", "1"), ("a", "2"), ("b", None)]
    r = httpx.get(url, params=params)
    print(r.url)
    ```

=== "Niquests"

    ```{.python .play}
    import niquests

    url = "https://httpbingo.org/get"
    params = [("a", "1"), ("a", "2"), ("b", "")]
    r = niquests.get(url, params=params)
    print(r.url)
    ```

### Event hooks

Use a [response hook](../guide/hooks.md) to inspect or update responses. This hook logs the URL of each response.

=== "HTTPX"

    ```{.python .record-httpx-hooks}
    import httpx

    def log_url(r):
        print("URL:", r.url)

    hooks = {"response": [log_url]}
    with httpx.Client(event_hooks=hooks) as client:
        client.get("https://httpbingo.org/get")
    ```

=== "Niquests"

    ```{.python .play}
    import niquests

    def log_url(r, *args, **kwargs):
        print("URL:", r.url)

    hooks = {"response": [log_url]}
    with niquests.Session(hooks=hooks) as client:
        client.get("https://httpbingo.org/get")
    ```

### ASGI/WSGI testing

*Added in 3.17.0.*

For a [local WSGI application](../guide/testing.md), replace `WSGITransport` with `Session(app=app)`. You can use a relative path for the same Flask route.

=== "HTTPX"

    ```{.python .record-httpx-wsgi}
    from flask import Flask
    import httpx

    app = Flask(__name__)

    @app.route("/")
    def hello():
        return "Hello World!"

    with httpx.Client(
        transport=httpx.WSGITransport(app=app),
    ) as client:
        r = client.get("http://testserver/")
        assert r.status_code == 200
        assert r.text == "Hello World!"
        print(r.status_code, r.text)
    ```

=== "Niquests"

    ```{.python .record-niquests-wsgi}
    from flask import Flask
    import niquests

    app = Flask(__name__)

    @app.route("/")
    def hello():
        return "Hello World!"

    with niquests.Session(
        app=app,
    ) as client:
        r = client.get("/")
        assert r.status_code == 200
        assert r.text == "Hello World!"
        print(r.status_code, r.text)
    ```

For FastAPI, replace `ASGITransport` with `AsyncSession(app=app)`. The route and response checks stay the same.

=== "HTTPX"

    ```{.python .record-httpx-asgi-transport}
    import asyncio
    from fastapi import FastAPI
    import httpx

    app = FastAPI()

    @app.get("/")
    async def hello():
        return {"message": "Hello World!"}

    async def main():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
        ) as client:
            r = await client.get("http://testserver/")
            print(r.status_code, r.json())

    asyncio.run(main())
    ```

=== "Niquests"

    ```{.python .record-niquests-asgi}
    import asyncio
    from fastapi import FastAPI
    import niquests

    app = FastAPI()

    @app.get("/")
    async def hello():
        return {"message": "Hello World!"}

    async def main():
        async with niquests.AsyncSession(
            app=app,
        ) as client:
            r = await client.get("/")
            print(r.status_code, r.json())

    asyncio.run(main())
    ```

!!! note "Application lifespan"

    With `AsyncSession`, manage ASGI startup and shutdown in your test fixture. A synchronous `Session(app=app)` uses a background thread and handles lifespan events for you. See [WSGI and ASGI testing](../guide/testing.md).

[Build a session](../tools/session.md) · [HTTPX API](https://www.python-httpx.org/api/)

</section>

<section class="migration-path" id="aiohttp" markdown="1">

## Migrate from aiohttp { #replace-an-aiohttp-client }

Keep your existing asyncio tasks and reuse one `AsyncSession`. The main change is where you await the response body. If your application already runs an event loop, call `await fetch()` in it instead of starting another loop with `asyncio.run()`.

| aiohttp | Niquests |
| --- | --- |
| `aiohttp.ClientSession()` | `niquests.AsyncSession()` |
| `async with client.get(url) as r` | `r = await session.get(url)` for a buffered response |
| `r.status` · `r.url` | `r.status_code` · `r.url` as a string |
| `await r.read()` · `await r.text()` | `r.content` · `r.text` for a buffered response |
| `await r.json()` | `r.json()` for a buffered response |
| `r.content.iter_chunked(n)` | `await r.iter_content(n)` with `stream=True` |

### Read JSON with AsyncSession

With the default `stream=False`, the body has arrived by the time `await session.get(...)` returns. Access `response.json()` directly. Set `trust_env` on the session to preserve aiohttp’s default behavior for environment proxies and netrc credentials.

=== "aiohttp"

    ```{.python .record-aiohttp-json}
    import asyncio
    from aiohttp import ClientSession

    async def fetch():
        base = "https://httpbingo.org"
        async with ClientSession(base_url=base) as s:
            params = {"page": 1}
            async with s.get("/get", params=params) as r:
                r.raise_for_status()
                body = await r.json()
                print(r.status, body["args"])

    asyncio.run(fetch())
    ```

=== "Niquests"

    ```{.python .play}
    import asyncio
    from niquests import AsyncSession

    async def fetch():
        base = "https://httpbingo.org"
        async with AsyncSession(base_url=base) as s:
            s.trust_env = False
            params = {"page": 1}
            r = await s.get("/get", params=params)
            r.raise_for_status()
            body = r.json()
            print(r.status_code, body["args"])

    asyncio.run(fetch())
    ```

If your application uses `ClientSession(raise_for_status=True)`, call `response.raise_for_status()` after the request or move the policy into a [response hook](../guide/hooks.md). Keep any special handling for missing resources, empty bodies and unexpected JSON content types.

### Stream a download

Use `stream=True` for incremental reads. Keep the response context open around the loop so that leaving early releases the connection.

=== "aiohttp"

    ```{.python .record-aiohttp-stream}
    import asyncio
    from aiohttp import ClientSession

    async def download():
        url = "https://httpbingo.org/bytes/16384"
        async with ClientSession() as s:
            async with s.get(url) as r:
                r.raise_for_status()
                chunks = r.content.iter_chunked(4096)
                size = 0
                async for chunk in chunks:
                    size += len(chunk)
                print(size)

    asyncio.run(download())
    ```

=== "Niquests"

    ```{.python .play}
    import asyncio
    from niquests import AsyncSession

    async def download():
        url = "https://httpbingo.org/bytes/16384"
        async with AsyncSession() as s:
            s.trust_env = False
            async with await s.get(url, stream=True) as r:
                r.raise_for_status()
                chunks = await r.iter_content(4096)
                size = 0
                async for chunk in chunks:
                    size += len(chunk)
                print(size)

    asyncio.run(download())
    ```

The example counts decoded bytes. For compressed bytes on native Python, see [raw response content](../guide/responses.md#raw-response-content).

### Map ClientTimeout and TCPConnector

- Map `sock_connect` and `sock_read` to a [connect and read timeout](../guide/errors.md#timeouts), for example `AsyncSession(timeout=(3, 15))`. Keep a separate overall deadline if you rely on `ClientTimeout(total=...)`. On Python 3.11 and later, wrap the whole operation in `asyncio.timeout(...)`.
- Use `pool_maxsize` to size each origin’s connection pool. `pool_connections` counts cached pools. For a global limit on concurrent work, keep a [fixed set of workers](../cookbook/bounded-concurrency.md).
- Preserve existing `asyncio.gather()` calls. Try [multiplexing](../guide/multiplexing.md) separately after verifying that the port behaves as expected.

### Check redirects, errors and WebSockets

Keep `allow_redirects` explicit where the caller inspects an intermediate response. Compare the final URL and redirect history, including relative paths when a base URL contains a path prefix.

Map caught exceptions by their role. For example, handle `niquests.HTTPError` for status failures, `niquests.ConnectionError` for connection failures and `niquests.Timeout` for request timeouts. Review the [exception navigator](../tools/exceptions.md) before changing a shared error handler.

For `ws_connect()`, open a WebSocket with `await session.get("wss://…")`. Use the response’s `extension` to send and receive payloads. The [WebSocket guide](../guide/websockets.md) covers message types and closing the connection.

[Build an async session](../tools/session.md?mode=async) · [Async guide](../guide/async.md) · [aiohttp client reference](https://docs.aiohttp.org/en/stable/client_reference.html)

</section>

<section class="migration-path" id="requests" markdown="1">

## Migrate from Requests { #moving-from-requests }

Niquests is a Requests alternative for projects that need HTTP/2, HTTP/3 or async support. Start with the import. Keep the existing session lifetime, timeouts and error handling while you test the change.

| Requests | Niquests |
| --- | --- |
| `import requests` | `import niquests as requests` during migration |
| `requests.Session()` | `niquests.Session()` when using the new name |
| `params=`, `data=`, `json=`, `files=` | Keep the same request arguments |
| `response.iter_content(n)` | Keep `stream=True` and the response context manager |
| `urllib3.util.Retry` | `niquests.RetryConfiguration` |

### Change one import { #developer-migration }

Try the existing Requests interface against an endpoint that echoes its URL.

=== "Requests"

    ```{.python .record-requests-client}
    import requests

    url = "https://httpbingo.org/get"
    with requests.Session() as session:
        r = session.get(url, timeout=10)
        r.raise_for_status()
        print(r.json()["url"])
    ```

=== "Niquests"

    ```{.python .play}
    import niquests as requests

    url = "https://httpbingo.org/get"
    with requests.Session() as session:
        r = session.get(url, timeout=10)
        r.raise_for_status()
        print(r.json()["url"])
    ```

You can then switch to `import niquests` and use `niquests.Session` directly. Niquests negotiates HTTP/2 and HTTP/3 where supported. Existing synchronous code can stay synchronous.

### Check behavior before switching

- **Timeouts**. Niquests sets [default timeouts](../guide/errors.md#timeouts). Keep explicit timeouts if your application depends on them.
- **Decoding**. [Response text](../guide/responses.md#response-content) can be `None` when Niquests cannot determine an encoding. Use `r.content` if you expect bytes.
- **Trust**. Review [certificate verification](../guide/certificates.md) and the trust store available on each deployment platform.
- **Transport extensions**. Check any custom adapters and code that interacts directly with `r.raw` against the [adapter reference](../api/adapters.md).

For retry and timeout configuration, prefer `niquests.RetryConfiguration` and `niquests.TimeoutConfiguration`. For transport types, `niquests.packages.urllib3` gives you the transport Niquests uses even when upstream urllib3 is installed alongside it.

### Move a retry policy

For a session that only calls HTTPS endpoints, pass the retry policy to `Session` directly. If you mounted different policies by scheme or host, keep [prefix-specific adapters](../guide/adapters.md).

=== "Requests"

    ```{.python .record-requests-retry}
    import requests
    from requests.adapters import HTTPAdapter
    from urllib3.util import Retry

    url = "https://httpbingo.org/get"
    policy = Retry(total=2, backoff_factor=0.25)

    with requests.Session() as session:
        adapter = HTTPAdapter(max_retries=policy)
        session.mount("https://", adapter)
        r = session.get(url, timeout=10)
        print(r.status_code)
    ```

=== "Niquests"

    ```{.python .record-niquests-retry}
    import niquests
    from niquests import RetryConfiguration

    url = "https://httpbingo.org/get"
    policy = RetryConfiguration(
        total=2, backoff_factor=0.25
    )

    with niquests.Session(retries=policy) as session:
        r = session.get(url, timeout=10)
        print(r.status_code)
    ```

### Keep your extensions

[Check the compatibility table](../community/extensions.md#extensions-from-requests-to-niquests) before changing imports in an application that uses Requests plugins. If you use requests-cache or requests-mock, compare [niquests-cache](../extensions/cache.md) and [niquests-mock](../extensions/testing.md) with your current setup.

### Test a library that accepts sessions { #maintainer-migration }

If your library accepts a session from callers, exercise the same interface with each supported client. Test redirects, uploads, error responses and streamed reads against a local HTTP server.

A test library that patches `requests.adapters` may never see traffic from Niquests. For in-process applications, use the [WSGI and ASGI adapters](../guide/testing.md). Keep a real server for tests that depend on sockets, TLS or HTTP negotiation.

[Build a session](../tools/session.md) · [Requests API](https://requests.readthedocs.io/en/latest/api/)

</section>
