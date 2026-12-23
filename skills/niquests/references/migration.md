# Migrate a client to Niquests

Identify the library, client lifetime, request options and which response fields the caller consumes. Preserve the existing contract first. Keep `multiplexed=False` during the port. Requests that already overlap via asyncio can keep their scheduling. Use the same local endpoint to check each translation. Inspect the project's installed versions for defaults.

## From HTTPX

| [HTTPX API](https://www.python-httpx.org/api/) | Niquests replacement |
| --- | --- |
| `Client` and `AsyncClient` | `Session` and `AsyncSession`. Keep `with` or `async with`. Manually managed async clients use `await s.close()`. |
| `follow_redirects=False` by default | Pass `allow_redirects=False` per request where required. Niquests GET normally follows redirects. `r.next` holds the next prepared request when available. |
| `content=payload` | `data=payload` for raw bytes. Keep `json=` for JSON and `data=mapping` for forms. |
| Client params plus repeated query fields | With `Session(params={"page": 1})` pass `params={"tag": ["one", "two"]}` to keep `page=1`. Passing `[("tag", "one"), ("tag", "two")]` replaces the session params. For exact pair order construct the complete list explicitly. |
| `response.url`, `is_success`, `raise_for_status()` | The URL is a string. Niquests `raise_for_status()` raises on 4xx and 5xx and returns the response otherwise. Check `200 <= r.status_code < 300` to preserve HTTPX's stricter success rule. |
| `client.stream("GET", url)` | `with s.get(url, stream=True) as r` or `async with await s.get(url, stream=True) as r` |
| `aiter_bytes()`, `aiter_raw()`, `aiter_lines()` | Iterate `await r.iter_content(n)`, `await r.iter_raw(n)` or `r.iter_lines(decode_unicode=True)` respectively. Without an encoding, lines can still be bytes. |
| `Timeout`, `Limits` | Translate connect/read settings. Preserve any write, pool-wait or overall deadlines separately. `pool_maxsize` is per origin. |
| `proxy=`, `trust_env=`, `http2=True` | Use scheme-keyed `proxies=` and set `s.trust_env`. Niquests can already negotiate HTTP/2. For strict HTTP/1.1 compatibility disable HTTP/2 and HTTP/3. |
| `ASGITransport` or `WSGITransport` | Use `app=app` with relative paths. Drop the test client's `http://testserver` base URL so the request stays in process. |

For a port of `(await client.get(url)).raise_for_status().json()` with HTTPX's default redirect behavior, split the status check from parsing. This example exposes Niquests exceptions.

```python
from niquests.exceptions import HTTPError


async def get_success_json(session, url):
    r = await session.get(url, allow_redirects=False)
    r.raise_for_status()
    if not 200 <= r.status_code < 300:
        raise HTTPError(f"Expected success, got {r.status_code}", response=r)
    return r.json()
```

Niquests async clients use asyncio. Check the runtime before changing an HTTPX application using Trio. Translate `HTTPStatusError` to `niquests.exceptions.HTTPError` at the caller boundary and handle transport errors separately.

For HTTPX's default UTF-8 fallback on a stream with no declared encoding, set `r.encoding = r.encoding or "utf-8"` **before** iteration. Preserve any custom default encoding from the old client. Test a non-ASCII line split across chunks and the final line without a newline. See [stream readers](streaming.md).

## From aiohttp

| [aiohttp client](https://docs.aiohttp.org/en/stable/client_reference.html) | Niquests replacement |
| --- | --- |
| `aiohttp.ClientSession` | `niquests.AsyncSession`. Set `s.trust_env = False` to retain aiohttp's default environment policy. |
| `async with client.get(url) as r` | For buffered responses use `r = await s.get(url)`. For streams use `async with await s.get(url, stream=True) as r`. |
| `r.status`, `await r.read()`, `await r.text()`, `await r.json()` | Buffered response uses `r.status_code`, `r.content`, `r.text`, `r.json()`. On a stream use `await r.content`, `await r.text` or `await r.json()`. |
| `r.content.iter_chunked(n)` | Use `async for chunk in await r.iter_content(n)`. For encoded bytes use `iter_raw` on a native stream. |
| `raise_for_status=True` or custom status handler | Check `r.raise_for_status()` explicitly or port the handler to an async response hook. Preserve any special handling of 404 or empty success responses. |
| `ClientTimeout(total=..., sock_connect=..., sock_read=...)` | Translate connect and read limits to `timeout=(connect, read)`. For an overall deadline on Python 3.11+ wrap the entire operation in `asyncio.timeout(total)`. |
| `TCPConnector(limit=..., limit_per_host=...)` | Use `pool_maxsize` for per-origin connection capacity. Keep a separate application limit if required. `pool_connections` counts retained pools. |
| `ws_connect()`, `send_str()`, `receive()` | `await s.get("wss://...")` then `await r.extension.send_payload(text)` and `await r.extension.next_payload()`. Expect text, bytes or `None` instead of a `WSMessage`. Close the extension. |

For a port of a streamed aiohttp download, let the caller keep its session and async writer. Keep the response context around the **entire** iteration.

```python
async def stream_to(session, url, write):
    async with await session.get(url, stream=True) as r:
        r.raise_for_status()
        async for chunk in await r.iter_content(65536):
            await write(chunk)
```

Check URL joining. With `base_url="https://service.example/v1/"`, aiohttp resolves `"/items"` at the root. Niquests keeps `/v1/items`. Use an origin-only base or an explicit absolute URL when targeting the root.

Preserve the caller's JSON policy. For valid JSON labeled `text/plain`, aiohttp's default `await r.json()` raises `ContentTypeError` while Niquests can parse it. If the caller depends on that rejection, check `r.headers.get("Content-Type", "").partition(";")[0].strip().lower()` against the endpoint's accepted media types before parsing. Include intended `application/*+json` types. Respect an intentional `content_type=None` opt-out. Handle empty successes separately and map errors at the application boundary.

## From Requests

`import niquests as requests` works for many leaf modules. Audit direct imports, exception classes, type checks, custom authentication, adapter mounts and plugins. Replace `requests.exceptions` catches with the appropriate `niquests.exceptions` types. Niquests uses finite method defaults even when `timeout=None` is passed. Check text decoding and absent bodies. Niquests can return `None` for empty text. Test the return value of `raise_for_status()` if the caller uses it.

Keep the existing session scope, CA, client certificate and environment policy. A Requests adapter subclass needs a compatibility check before mounting. Validate the existing HTTP/1.1 behavior first when a plugin depends on connection internals. Leave protocol negotiation enabled for ordinary clients.

For retry and timeout configuration use `niquests.RetryConfiguration` and `niquests.TimeoutConfiguration`. For plugins that require the matching transport, use `from niquests.packages import urllib3`. Niquests uses urllib3-future, which can coexist with upstream urllib3. Test the project's lockfile and relevant plugin import orders in isolation.

## Verify the port

Check a success, a redirect and a failure against the same controlled local service with fresh client state. Compare the received method, path, repeated query fields, headers, cookies and payload. For uploads compare parsed parts. For streaming test early exit and another request on the same session. Preserve application exceptions when they are part of the public interface.
