# Process responses as they arrive

A dashboard should be able to show a fast result while another request is still in flight. Submit a slow request first, then print each result as soon as it’s ready.

=== "Sync"

    ```{.python .record-as-completed}
    from niquests import Session

    with Session(base_url="https://httpbingo.org", multiplexed=True, timeout=10) as session:
        pending = {path: session.get(path) for path in ["/delay/1", "/get"]}
        while pending:
            session.gather(max_fetch=1)
            for path, response in list(pending.items()):
                if response.lazy:
                    continue
                response.raise_for_status()
                print(path, response.status_code)
                del pending[path]
    ```

=== "Async"

    ```{.python .record-as-completed_async}
    import asyncio
    from niquests import AsyncSession


    async def main():
        async with AsyncSession(base_url="https://httpbingo.org", multiplexed=True, timeout=10) as session:
            pending = {path: await session.get(path) for path in ["/delay/1", "/get"]}
            while pending:
                await session.gather(max_fetch=1)
                for path, response in list(pending.items()):
                    if response.lazy:
                        continue
                    response.raise_for_status()
                    print(path, response.status_code)
                    del pending[path]


    asyncio.run(main())
    ```

## Look at the order

On HTTP/2 or HTTP/3, `/get` usually finishes before `/delay/1`. The order can change. On HTTP/1.1 both responses may already be available when the loop starts.

`gather(max_fetch=1)` lets the HTTPS adapter resolve one pending response at a time. Check `response.lazy` before reading the status so you only touch completed results. The loop removes each one after printing it.

[When responses resolve](../guide/multiplexing.md) · [Gather the whole batch](multiplex.md)
