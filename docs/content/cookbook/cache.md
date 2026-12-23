# Cache PyPI responses across runs

A script that checks a package version every minute can reuse the same response for five minutes. Store the result in SQLite, close the session and open another one to prove the data is still there.

```sh
pip install niquests-cache
```

=== "Sync"

    ```{.python .record-cache}
    from niquests_cache import CachedSession

    url = "https://pypi.org/pypi/niquests/json"
    with CachedSession(cache_name="packages", timeout=10) as client:
        release = client.get(url, expire_after=300)
        release.raise_for_status()
        print("Release", release.json()["info"]["version"])

    # Open a second session and forbid any network requests.
    with CachedSession(cache_name="packages") as offline:
        saved = offline.get(url, only_if_cached=True)
        saved.raise_for_status()
        print("Cached", saved.json()["info"]["version"])
    ```

=== "Async"

    ```{.python .record-cache_async}
    import asyncio
    from niquests_cache import AsyncCachedSession


    async def main():
        url = "https://pypi.org/pypi/niquests/json"
        async with AsyncCachedSession(cache_name="packages", timeout=10) as client:
            release = await client.get(url, expire_after=300)
            release.raise_for_status()
            print("Release", release.json()["info"]["version"])

        # Open a second session and forbid any network requests.
        async with AsyncCachedSession(cache_name="packages") as offline:
            saved = await offline.get(url, only_if_cached=True)
            saved.raise_for_status()
            print("Cached", saved.json()["info"]["version"])


    asyncio.run(main())
    ```

## Check the second lookup

The `Release` and `Cached` lines should show the same version. The second session uses `only_if_cached=True`, so a cache miss would return `504`. Run the script again from the same directory to reuse `packages.sqlite`.

Change `expire_after` to suit the freshness you need. Use a writable directory and only persist data you intend to keep.

[Cache settings and backends](../extensions/cache.md) · [Check multiple packages](multiplex.md)
