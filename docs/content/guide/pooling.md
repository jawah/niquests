# Connection pooling

A session keeps connections ready for reuse. Size its pools according to the number of origins you contact and how many connections you need at once.

<div class="guide-diagram" data-chart="pool" markdown="1">

**Where does a session send the next request?**

- **First request** The session opens a connection to api.example and keeps it available after reading the response.
- **Same origin** A second request can reuse the idle connection, even if the URL path changes.
- **New origin** A request to cdn.example uses a separate pool. The first connection remains available for api.example.

</div>

[Watch 100 requests share a connection pool](../tools/architecture.md#scheduler).

## Size the connection pool { #scale-your-session-pool }

The two limits in `Session(pool_connections=10, pool_maxsize=10)` measure different things.

- `pool_connections` controls how many origin pools the adapter keeps. Increase it when you regularly revisit many hosts.
- `pool_maxsize` controls connection capacity within one pool. On HTTP/2 and HTTP/3, a connection can carry several requests at once, subject to the peer’s stream limit.

For example, sending 100 requests to one origin does not require 100 pools. Use the [session builder](../tools/session.md?section=pools) to adjust both limits.

### Pool connections

After requests to three distinct origins, `pool_connections=2` retains the two
most recently used origin pools, for `www.cloudflare.com` and `www.python.org`. The idle pool for `httpbingo.org` is evicted from the cache.

=== "Sync"

    ```{.python .record-pool-eviction}
    import niquests

    with niquests.Session(pool_connections=2) as s:
        s.get("https://httpbingo.org/get")
        s.get("https://www.cloudflare.com/robots.txt")
        s.get("https://www.python.org/robots.txt")
        print(s)
    ```

=== "Async"

    ```{.python .record-pool-eviction_async}
    import asyncio
    import niquests


    async def main():
        async with niquests.AsyncSession(pool_connections=2) as s:
            await s.get("https://httpbingo.org/get")
            await s.get("https://www.cloudflare.com/robots.txt")
            await s.get("https://www.python.org/robots.txt")
            print(s)


    asyncio.run(main())
    ```

!!! attention

    For backward compatibility, this cache size applies per mounted adapter.
    The default HTTP and HTTPS adapters each retain up to two origin pools when
    `pool_connections=2`, so pools for up to four origins may be retained
    across both schemes.

### Pool maxsize

Setting `pool_maxsize=2` configures a capacity of two connections for each
origin pool. This setting matters primarily in concurrent async
or threaded environments.

## Inspecting pooling state or connections

*Added in 3.16.0.*

Print the session to see which adapters and origin pools it holds, the open connections and the schemes in use.

=== "Sync"

    ```{.python .record-inspect-pools}
    import niquests

    with niquests.Session() as session:
        response = session.get("https://httpbingo.org/get")
        print(session)
    ```

=== "Async"

    ```{.python .record-inspect-pools_async}
    import asyncio
    import niquests


    async def main():
        async with niquests.AsyncSession() as session:
            response = await session.get("https://httpbingo.org/get")
            print(session)


    asyncio.run(main())
    ```

!!! warning

    Building this representation inspects pool internals and can be expensive.
    Do not call it on a hot path.

## Next steps

- [Measure connection timings](timings.md)
- [Schedule lazy responses](multiplexing.md)
- [Diagnose a slow request](../cookbook/diagnose.md)
- [Session API](../api/sessions.md)
