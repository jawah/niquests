# Sessions { #sessions-and-prepared-requests }

## Session objects

Use a `Session` to share cookies, headers and other settings across requests. A session can also [reuse a connection](../guide/pooling.md) when you make several requests to the same host.

The first request below sets a cookie. The next one asks HTTPBingo which cookies it received.

=== "Sync"

    ```{.python .record-session-cookies}
    import niquests

    url = "https://httpbingo.org/cookies"
    with niquests.Session() as session:
        session.get(url + "/set?sessioncookie=123456789")
        response = session.get(url)
        print(response.json()["cookies"])
        # {'sessioncookie': '123456789'}
    ```

=== "Async"

    ```{.python .record-session-cookies_async}
    import asyncio
    import niquests


    async def main():
        url = "https://httpbingo.org/cookies"
        async with niquests.AsyncSession() as session:
            await session.get(url + "/set?sessioncookie=123456789")
            response = await session.get(url)
            print(response.json()["cookies"])
            # {'sessioncookie': '123456789'}


    asyncio.run(main())
    ```

Set default credentials and headers on the session. Both `x-test` and `x-test2` are sent in the following example.

=== "Sync"

    ```{.python .record-session-headers}
    import niquests

    with niquests.Session() as s:
        s.auth = ('user', 'pass')
        s.headers.update({'x-test': 'true'})

        # both 'x-test' and 'x-test2' are sent
        r = s.get('https://httpbingo.org/headers', headers={'x-test2': 'true'})
        print(r.request.headers["x-test"], r.request.headers["x-test2"])
    ```

=== "Async"

    ```{.python .record-session-headers_async}
    import asyncio
    import niquests


    async def main():
        async with niquests.AsyncSession() as s:
            s.auth = ('user', 'pass')
            s.headers.update({'x-test': 'true'})

            # both 'x-test' and 'x-test2' are sent
            r = await s.get('https://httpbingo.org/headers', headers={'x-test2': 'true'})
            print(r.request.headers["x-test"], r.request.headers["x-test2"])


    asyncio.run(main())
    ```

*Added in 3.19.*

Any dictionaries that you pass to a request method will be merged with the
session-level values that are set. The method-level parameters override session
parameters.

Note, however, that method-level parameters will *not* be persisted across
requests, even if using a session. This example will only send the cookies
with the first request, but not the second:

=== "Sync"

    ```{.python .record-request-cookies}
    import niquests

    with niquests.Session() as s:

        r = s.get('https://httpbingo.org/cookies', cookies={'from-my': 'browser'})
        print(r.json()['cookies'])
        # {'from-my': 'browser'}

        r = s.get('https://httpbingo.org/cookies')
        print(r.json()['cookies'])
        # {}
    ```

=== "Async"

    ```{.python .record-request-cookies_async}
    import asyncio
    import niquests


    async def main():
        async with niquests.AsyncSession() as s:

            r = await s.get('https://httpbingo.org/cookies', cookies={'from-my': 'browser'})
            print(r.json()['cookies'])
            # {'from-my': 'browser'}

            r = await s.get('https://httpbingo.org/cookies')
            print(r.json()['cookies'])
            # {}


    asyncio.run(main())
    ```

If you want to manually add cookies to your session, use the
[Cookie utility functions](../api/cookies.md) to manipulate
`Session.cookies`.

Sessions can also be used as context managers:

=== "Sync"

    ```{.python .record-close-session}
    import niquests

    with niquests.Session() as s:
        s.get('https://httpbingo.org/cookies/set?sessioncookie=123456789')
        print(s.cookies.get("sessioncookie"))
    ```

=== "Async"

    ```{.python .record-close-session_async}
    import asyncio
    import niquests


    async def main():
        async with niquests.AsyncSession() as s:
            await s.get('https://httpbingo.org/cookies/set?sessioncookie=123456789')
            print(s.cookies.get("sessioncookie"))


    asyncio.run(main())
    ```

The context manager closes the session when the block ends, even if an exception occurs.

!!! note "Omit a session default for one request"

    To omit a key from a session dictionary such as `session.headers`, set that key to `None` in the request’s dictionary.

## Choose session defaults

[Build a session](../tools/session.md) to try settings together and download a Python script. For every argument, type and default, see the [`Session`](../api/sessions.md#niquests.Session) and [`AsyncSession`](../api/sessions.md#niquests.AsyncSession) reference.

| Goal | Start with |
| --- | --- |
| Call the same API repeatedly | [`base_url`](../api/sessions.md#niquests.Session--base_url), `headers`, `auth` and `params` |
| Submit several requests to one origin | [`multiplexed=True`](../guide/multiplexing.md) and `session.gather()` |
| Choose how to connect | [`resolver`](../guide/dns.md), [`happy_eyeballs`](../guide/happy-eyeballs.md) and [HTTP versions](../tools/session.md) |
| Tune connection reuse | [`pool_connections` and `pool_maxsize`](../guide/pooling.md) |
| Set deadlines and retries | [`timeout`](../guide/errors.md#timeouts) and [`retries`](../cookbook/retries.md) |
| Choose a trust store or client certificate | [`verify`](../guide/certificates.md) and [`cert`](../guide/mtls.md) |
| Call a local Python application | [`app`](../guide/testing.md) for WSGI or ASGI with `Session`, or ASGI with `AsyncSession` |

### Custom JSON encoding

Pass a callable to `json_encoder` to serialize objects such as dates. It receives the value of `json=` and returns `str` or `bytes`.

=== "Sync"

    ```{.python .play}
    import niquests
    import json
    from datetime import date

    encoder = lambda value: json.dumps(value, default=str)
    with niquests.Session(json_encoder=encoder) as session:
        response = session.post(
            "https://httpbingo.org/post", json={"day": date(2026, 1, 15)}
        )
    print(response.json()["json"])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests
    import json
    from datetime import date


    async def main():
        encoder = lambda value: json.dumps(value, default=str)
        async with niquests.AsyncSession(json_encoder=encoder) as session:
            response = await session.post(
                "https://httpbingo.org/post", json={"day": date(2026, 1, 15)}
            )
        print(response.json()["json"])


    asyncio.run(main())
    ```

The top-level request helpers and their asynchronous counterparts also accept
`json_encoder` and `tls_configuration`. These options configure the temporary
session created for that one call.

To send explicitly configured cookies but ignore all `Set-Cookie` response headers,
construct a session with `allow_incoming_cookies=False`. The setting applies to direct
responses and redirect history; it does not remove cookies already in the jar:

```{.python .record-outgoing-only}
import niquests

with niquests.Session(cookies={"outgoing": "yes"}, allow_incoming_cookies=False) as session:
    r = session.get("https://httpbingo.org/cookies/set?incoming=no")
    print(r.json()["cookies"])
    print(session.cookies.get_dict())
```

### Resolver objects and ownership

Passing a resolver URL or description makes the session instantiate and own the
resolver; closing the session closes that resolver. Passing an already instantiated
resolver object transfers no ownership: the caller remains responsible for closing it,
and it remains available after the session closes. Synchronous sessions require a
synchronous resolver object, while asynchronous sessions require its asynchronous
counterpart. Resolver descriptions are available as
`ResolverDescription` and
`AsyncResolverDescription` from
`niquests.packages.urllib3`.

## Setting a base URL

!!! note

    Available in version 3.11+

You can avoid repeated URL concatenation when a session targets one server or base path.
Configure it as follows:

=== "Sync"

    ```{.python .play}
    import niquests

    with niquests.Session(base_url="https://httpbingo.org") as s:
        r = s.get("/headers")
        print(r.url)
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests


    async def main():
        async with niquests.AsyncSession(base_url="https://httpbingo.org") as s:
            r = await s.get("/headers")
            print(r.url)


    asyncio.run(main())
    ```

### Overriding the scheme per request

!!! note

    Available in version 3.19+

Use `override_scheme` to reach a WebSocket or SSE endpoint on the same host as your HTTP API. The session applies the new scheme after combining the request path with `base_url`. It ignores this option if you haven’t set a base URL.

=== "Sync"

    ```{.python .play}
    import niquests

    with niquests.Session(base_url="https://httpbingo.org") as s:
        # Internally targets "sse://httpbingo.org/sse".
        r = s.get('/sse', override_scheme="sse")
        print(r.extension.next_payload())
        r.extension.close()
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests


    async def main():
        async with niquests.AsyncSession(base_url="https://httpbingo.org") as s:
            # Internally targets "sse://httpbingo.org/sse".
            r = await s.get('/sse', override_scheme="sse")
            print(await r.extension.next_payload())
            await r.extension.close()


    asyncio.run(main())
    ```

## Keep-alive

Thanks to urllib3.future, persistent connections are automatic within a session.
Requests reuse an appropriate available connection.

Note that connections are only released back to the pool for reuse once all body
data has been read; be sure to either set `stream` to `False` or read the
`content` property of the `Response` object.

*Added in 3.10.*

Niquests can maintain an HTTP connection with a scheduled task for each host,
regardless of the negotiated protocol.

=== "Sync"

    ```{.python .record-keepalive}
    import niquests

    with niquests.Session(keepalive_delay=600, keepalive_idle_window=60) as session:
        r = session.get("https://httpbingo.org/get")
        print(r.status_code, r.http_version)
    ```

=== "Async"

    ```{.python .record-keepalive_async}
    import asyncio
    import niquests


    async def main():
        async with niquests.AsyncSession(keepalive_delay=600, keepalive_idle_window=60) as session:
            r = await session.get("https://httpbingo.org/get")
            print(r.status_code, r.http_version)


    asyncio.run(main())
    ```

These defaults set a maximum connection age of 10 minutes and send PING frames after
60 seconds of inactivity.

PING frames are sent only over HTTP/2 or HTTP/3. Any connection activity, including
unsolicited incoming data, resets the idle window.

!!! note

    Set `keepalive_idle_window=None` to disable pings while keeping the age limit.
    Set `keepalive_delay=None` to disable both.

!!! warning

    Do not set `keepalive_idle_window` below 30 seconds. Values below one
    second are clamped to one second. Frequent PING frames reduce pool performance and
    may cause the server to close the connection.

With urllib3-future 2.25.912, the pool checks `keepalive_delay` before reusing a connection,
including on HTTP/1.1. Once the connection reaches that age, pings stop. The pool lets
pending requests finish and replaces the expired connection on the next checkout.

## Blocking or non-blocking?

For a synchronous response, accessing `Response.content`
blocks until the body has been downloaded. With `multiplexed=True`, request submission
can return lazy responses without waiting for each server response, but resolving those
responses with `gather`, accessing a lazy attribute, or consuming a body still blocks the calling thread.

Use `AsyncSession` when the event loop must remain available. Its
request methods and `gather` are awaitable, and streamed bodies use
`AsyncResponse`. Submit multiple multiplexed requests before gathering
or consuming them. Reading each response immediately can serialize the work.

=== "Sync"

    ```{.python .record-gather-batch}
    import niquests

    with niquests.Session(multiplexed=True) as session:
        responses = [
            session.get("https://httpbingo.org/delay/2"),
            session.get("https://httpbingo.org/delay/1"),
        ]
        session.gather(*responses)
        for response in responses:
            print(response.status_code)
    ```

=== "Async"

    ```{.python .record-gather-batch_async}
    import asyncio
    import niquests


    async def main():
        async with niquests.AsyncSession(multiplexed=True) as session:
            responses = [
                await session.get("https://httpbingo.org/delay/2"),
                await session.get("https://httpbingo.org/delay/1"),
            ]
            await session.gather(*responses)
            for response in responses:
                print(response.status_code)


    asyncio.run(main())
    ```

Calling `gather` without response arguments resolves all pending responses.
`gather(*responses, max_fetch=n)` limits each mounted adapter to resolving at most
`n` responses during that call. Close the session only after pending responses have
been gathered or discarded; a context manager provides deterministic adapter and
resolver cleanup.

## Thread safety

Niquests sessions are designed to be thread-safe and task-safe. Report correctness or
lock-contention problems through the project's GitHub issue tracker.

## Next steps

- [Cache responses across requests](../extensions/cache.md)
- [Inspect a prepared request](../guide/prepared.md)
- [Size a connection pool](../guide/pooling.md)
- [Session API](../api/sessions.md)
