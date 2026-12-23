# Response caching { #niquests-cache }

[niquests-cache](https://pypi.org/project/niquests-cache/) stores HTTP responses so repeated requests can skip the network. A [connection pool](../guide/pooling.md) reuses the connection but still sends each request.

```sh
pip install niquests-cache
```

## Confirm a cache hit

The first request fetches a UUID. The second can only read the cache. It returns 504 on a miss, so a successful response with the same UUID confirms a hit.

=== "Sync"

    ```{.python .record-memory-cache}
    from niquests_cache import CachedSession

    url = "https://httpbingo.org/uuid"
    with CachedSession(backend="memory") as session:
        first = session.get(url, expire_after=60)
        first.raise_for_status()
        cached = session.get(url, only_if_cached=True)
        cached.raise_for_status()
        print(first.json()["uuid"] == cached.json()["uuid"])
    ```

=== "Async"

    ```{.python .record-memory-cache_async}
    import asyncio
    from niquests_cache import AsyncCachedSession


    async def main():
        url = "https://httpbingo.org/uuid"
        async with AsyncCachedSession(backend="memory") as session:
            first = await session.get(url, expire_after=60)
            first.raise_for_status()
            cached = await session.get(url, only_if_cached=True)
            cached.raise_for_status()
            print(first.json()["uuid"] == cached.json()["uuid"])


    asyncio.run(main())
    ```

## Choose storage

| Backend | Lifetime | When to use it |
| --- | --- | --- |
| `memory` | Current process | Tests and short-lived scripts |
| `sqlite` (default) | One database on disk | Reuse entries across runs |
| `filesystem` | One file per entry | Inspect cached responses individually |

Use `cached_session` to choose a cache location from the application name and your operating system’s conventions. Pass `aio=True` for an async session.

=== "Sync"

    ```{.python .record-cached-client}
    from niquests_cache import cached_session

    with cached_session(app_name="my-tool") as session:
        response = session.get("https://httpbingo.org/get")
        response.raise_for_status()
        print(response.status_code)
    ```

=== "Async"

    ```{.python .record-cached-client_async}
    import asyncio
    from niquests_cache import cached_session


    async def main():
        async with cached_session(app_name="my-tool", aio=True) as session:
            response = await session.get("https://httpbingo.org/get")
            response.raise_for_status()
            print(response.status_code)


    asyncio.run(main())
    ```

## Control freshness

On a cached session, set a lifetime in seconds or refresh an entry before it expires.

```{.python .record-refresh-cache}
from niquests_cache import CachedSession

url = "https://httpbingo.org/uuid"
with CachedSession(backend="memory") as session:
    first = session.get(url, expire_after=60)
    fresh = session.get(url, force_refresh=True)
    cached = session.get(url, only_if_cached=True)
    print("New response", first.json() != fresh.json())
    print("Cache updated", fresh.json() == cached.json())
```

Temporarily bypass the cache with `cache_disabled()`. Use `async with` for an async session.

```{.python .record-bypass-cache}
from niquests_cache import CachedSession

url = "https://httpbingo.org/uuid"
with CachedSession(backend="memory") as session:
    first = session.get(url, expire_after=60)
    with session.cache_disabled():
        response = session.get(url)
        print("Bypassed cache", response.json() != first.json())
    print("Original entry", session.get(url).json() == first.json())
```

See the [extension documentation](https://niquests-cache.readthedocs.io/en/latest/) for `session.settings`, cache keys, per-URL expiration and revalidation.

[Source and issues](https://github.com/Tatsh/niquests-cache) · [Requests cache migration](requests.md#requests-cache) · [All extensions](../community/extensions.md)
