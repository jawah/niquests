# Timeouts and errors

## Set a timeout { #timeouts }

Pass `timeout=5` to allow five seconds to connect and five seconds between reads. To give each operation a different limit, pass a pair such as `timeout=(3.05, 27)`. A response can take longer than either limit if the server keeps sending data.

=== "Sync"

    ```{.python .record-session-timeout}
    import niquests

    with niquests.Session(timeout=(3.05, 27)) as session:
        try:
            response = session.get("https://httpbingo.org/get")
            response.raise_for_status()
            print(response.status_code)
        except niquests.exceptions.Timeout:
            print("The request timed out")
    ```

=== "Async"

    ```{.python .record-session-timeout_async}
    import asyncio
    import niquests


    async def main():
        async with niquests.AsyncSession(timeout=(3.05, 27)) as session:
            try:
                response = await session.get("https://httpbingo.org/get")
                response.raise_for_status()
                print(response.status_code)
            except niquests.exceptions.Timeout:
                print("The request timed out")


    asyncio.run(main())
    ```

A request can override the session timeout. For named settings, use [`TimeoutConfiguration`](../api/configuration.md#niquests.TimeoutConfiguration).

```{.python .record-timeout-object}
import niquests

response = niquests.get(
    "https://httpbingo.org/get",
    timeout=niquests.TimeoutConfiguration(connect=3, read=9),
)
print(response.status_code)
```

!!! note "DNS and multiple addresses"

    Each connection attempt can take the full connect timeout. If a host has several addresses, `happy_eyeballs=True` lets a session try addresses concurrently. The synchronous system resolver can also delay a request when DNS is unresponsive. See [DNS resolvers](dns.md) and [Happy Eyeballs](happy-eyeballs.md) for resolver options.

## Errors and exceptions

Use the [exception navigator](../tools/exceptions.md) to look up a traceback or review exception inheritance.

A server can return an HTTP error after a successful connection. Try the example with status codes `404` and `200` to see when `raise_for_status()` raises an exception.

```{.python .play}
import asyncio
import niquests


async def main():
    r = await niquests.aget("https://httpbingo.org/status/404")
    try:
        r.raise_for_status()
        print(r.status_code)
    except niquests.HTTPError as error:
        print(error)


asyncio.run(main())
```

| To handle | Catch |
| --- | --- |
| DNS failure or a refused connection | [`ConnectionError`](../api/exceptions.md#niquests.ConnectionError) |
| Connect or read timeout | [`Timeout`](../api/exceptions.md#niquests.Timeout) |
| HTTP error reported by `raise_for_status()` | [`HTTPError`](../api/exceptions.md#niquests.HTTPError) |
| Too many redirects | [`TooManyRedirects`](../api/exceptions.md#niquests.TooManyRedirects) |

Catch [`RequestException`](../api/exceptions.md#niquests.RequestException) to handle these failures together.

## Default timeouts { #timeouts_1 }

When you omit `timeout`, the top-level functions use these defaults.

| Top-level call | Timeout |
| --- | --- |
| GET, HEAD and OPTIONS | 30 seconds |
| POST, PUT, PATCH, DELETE and QUERY | 120 seconds |
| `request()` and `arequest()` | 120 seconds |

For `Session` and `AsyncSession`, the request timeout takes precedence over the session setting. When both are `None`, POST, PUT, PATCH, DELETE and QUERY use 120 seconds. Other methods, including custom ones, use 30 seconds.

Passing `None` to a session request leaves these defaults in effect. Use `TimeoutConfiguration` to change individual deadlines. Keep a finite timeout for external services.

## Next steps

- [Set timeouts and retries in the session builder](../tools/session.md?section=timeouts)
- [Retry rate-limited requests](../cookbook/retries.md)
- [Look up an exception](../tools/exceptions.md)
- [Measure connection timings](timings.md)
- [Exception API](../api/exceptions.md)
