# Retry a rate-limited API request

An inventory API asks you to wait one second before trying again. Run both sides in memory to see Niquests recover from a real `429` response without a manual retry loop.

```sh
pip install niquests fastapi
```

=== "Sync"

    ```{.python .record-retries}
    from fastapi import FastAPI, Response
    from niquests import LeakyBucketLimiter, RetryConfiguration, Session

    app = FastAPI()
    attempts = 0


    @app.get("/inventory/{item}")
    async def inventory(item: str):
        global attempts
        attempts += 1
        if attempts == 1:
            return Response(status_code=429, headers={"Retry-After": "1"})
        return {"available": {"tea": 12, "coffee": 8, "milk": 5}[item]}


    policy = RetryConfiguration(
        total=2, allowed_methods={"GET"}, status_forcelist=[429, 503], backoff_factor=0.5
    )

    limit = LeakyBucketLimiter(rate=2)
    with Session(app=app, hooks=limit, retries=policy, timeout=10) as client:
        for item in ("tea", "coffee", "milk"):
            response = client.get(f"/inventory/{item}")
            response.raise_for_status()
            print(item, response.json()["available"])
        print(attempts, "attempts")
    ```

=== "Async"

    ```{.python .record-retries_async}
    import asyncio
    from fastapi import FastAPI, Response
    from niquests import AsyncLeakyBucketLimiter, AsyncSession, RetryConfiguration

    app = FastAPI()
    attempts = 0


    @app.get("/inventory/{item}")
    async def inventory(item: str):
        global attempts
        attempts += 1
        if attempts == 1:
            return Response(status_code=429, headers={"Retry-After": "1"})
        return {"available": {"tea": 12, "coffee": 8, "milk": 5}[item]}


    policy = RetryConfiguration(
        total=2, allowed_methods={"GET"}, status_forcelist=[429, 503], backoff_factor=0.5
    )


    async def main():
        limit = AsyncLeakyBucketLimiter(rate=2)
        async with AsyncSession(app=app, hooks=limit, retries=policy, timeout=10) as client:
            for item in ("tea", "coffee", "milk"):
                response = await client.get(f"/inventory/{item}")
                response.raise_for_status()
                print(item, response.json()["available"])
            print(attempts, "attempts")


    asyncio.run(main())
    ```

## What to expect

You should see stock counts for three items and `4 attempts`. The limiter spaces out calls to `get` at two per second. The server sends `Retry-After` on the first attempt, so Niquests waits one second and retries the tea lookup. The policy also allows exponential backoff if the server provides no delay.

For your own API, replace `app=app` with `base_url` pointing to your service. `total=2` permits up to two retries after the initial request. Only retry operations you can safely repeat.

[Rate limiters](../guide/hooks.md) · [Timeouts and errors](../guide/errors.md) · [Test an API](fastapi-test.md)
