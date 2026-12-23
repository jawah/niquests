# Responses and JSON

## Response content

Use `r.text` for the decoded body. HTTPBingo returns a JSON document that you can read as text or parse with `r.json()`.

=== "Sync"

    ```{.python .play}
    import niquests

    r = niquests.get('https://httpbingo.org/anything')
    print(r.text[:200])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests


    async def main():
        r = await niquests.aget('https://httpbingo.org/anything')
        print(r.text[:200])


    asyncio.run(main())
    ```

Read `r.text` for decoded text. Niquests uses the response headers to choose an encoding. Inspect or change it with `r.encoding`.

```{.python .play}
import niquests

r = niquests.get("https://httpbingo.org/encoding/utf8")
print(r.encoding)
r.encoding = "utf-8"
print(r.text[:60])
```

!!! warning

    If Niquests cannot decode the content to a string with confidence,
    it returns `None`.

HTML and XML can declare an encoding in the body. Check `r.content` for that declaration and set `r.encoding` before reading `r.text`. You can also use a custom codec registered with Python’s `codecs` module.

## Binary response content

Read `r.content` to obtain the response as bytes.

```{.python .play}
import niquests

r = niquests.get("https://httpbingo.org/image/png")
print(r.content[:8])  # PNG signature
```

The `gzip` and `deflate` content codings are automatically decoded for you.

The `br` content coding is automatically decoded for you if a Brotli library
like [brotli](https://pypi.org/project/brotli) or [brotlicffi](https://pypi.org/project/brotlicffi) is installed.

The `zstd` content coding is automatically decoded on Python 3.14 and later using
the standard-library `compression.zstd` module. On older Python versions, install
the [zstandard](https://pypi.org/project/zstandard) library or the `niquests[zstd]`
extra to enable it.

For image processing with Pillow, pass `BytesIO(r.content)` to `Image.open` after importing `BytesIO` from `io` and `Image` from `PIL`.

## JSON response content

Call `r.json()` to decode a JSON response into Python objects.

=== "Sync"

    ```{.python .play}
    import niquests

    r = niquests.get('https://httpbingo.org/anything')
    print(r.json()["method"])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests


    async def main():
        r = await niquests.aget('https://httpbingo.org/anything')
        print(r.json()["method"])


    asyncio.run(main())
    ```

In case the JSON decoding fails, `r.json()` raises an exception. For example, if
the response gets a 204 (No Content), or if the response contains invalid JSON,
attempting `r.json()` raises
`JSONDecodeError`. This wrapper exception
provides interoperability for multiple exceptions that may be thrown by different
Python versions and JSON serialization libraries.
`Response.json()` attempts
to parse the response body regardless of its `Content-Type` header.

An HTTP 500 response can contain perfectly valid JSON. Check `r.status_code` or call `r.raise_for_status()` before using the payload as a successful result.

!!! note

    Since Niquests 3.2,
    `r.raise_for_status()` is chainable because it
    returns the response when no error is raised.

!!! tip

    Niquests supports using `meteorjson` instead of the `json` standard
    library. To use that feature, install `meteorjson` or `niquests[speedups]`.
    This can dramatically improve performance.

!!! tip

    For typed objects, pass the bytes directly to a decoder such as `msgspec.json.decode(r.content, type=list[User])`. This avoids creating an intermediate dictionary.

## Raw response content

On native Python, `iter_raw()` exposes the response before content decoding. This example requests gzip and reads the two-byte signature. Use `stream=True` from the start. Once Niquests has buffered a decoded body you cannot recover the compressed stream.

=== "Sync"

    ```{.python .record-raw-gzip}
    from niquests import Session

    with Session() as session:
        url = "https://httpbingo.org/gzip"
        with session.get(url, stream=True) as response:
            response.raise_for_status()
            print(response.headers.get("Content-Encoding"))
            for block in response.iter_raw(2):
                print(block.hex())
                break
    ```

=== "Async"

    ```{.python .record-raw-gzip_async}
    import asyncio
    from niquests import AsyncSession


    async def main():
        async with AsyncSession() as session:
            url = "https://httpbingo.org/gzip"
            async with await session.get(url, stream=True) as response:
                response.raise_for_status()
                print(response.headers.get("Content-Encoding"))
                async for block in await response.iter_raw(2):
                    print(block.hex())
                    break


    asyncio.run(main())
    ```

For transport-specific operations, `response.raw` gives direct access to the underlying HTTP response. Use a single reader per stream. For a regular download use `iter_content()` to decode content automatically. [Save a stream to disk](../cookbook/download.md) or [compare the two byte counts](streaming.md#tracking-raw-download-progress).

## Response status codes

`niquests.codes.ok` is a readable alias for 200. `raise_for_status()` raises `HTTPError` on a 4xx or 5xx response and otherwise returns the response itself.

```{.python .play}
import niquests

with niquests.Session(base_url="https://httpbingo.org") as session:
    for status in (200, 404):
        r = session.get(f"/status/{status}")
        try:
            r.raise_for_status()
            print(r.status_code, r.status_code == niquests.codes.ok)
        except niquests.HTTPError:
            print("HTTP error", r.status_code)
```

## Compliance

HTTP defines how clients and servers exchange messages. Two choices you’ll encounter often are how to decode a response and which HTTP method to use.

### Encodings

When you read `response.text`, Niquests checks the encoding in the response headers. If the encoding is missing or invalid, [charset-normalizer](https://pypi.org/project/charset-normalizer/) tries to identify it from the body.

If you know the encoding, set `response.encoding` before reading `response.text`. Use `response.content` for bytes. Since version 3, `response.text` returns `None` when Niquests cannot identify a suitable encoding.

## Next steps

- [Stream a download](streaming.md)
- [Handle timeouts and errors](errors.md)
- [HTTP status codes](../api/status-codes.md)
