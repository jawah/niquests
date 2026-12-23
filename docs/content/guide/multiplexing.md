# Multiplexing

Send several requests before waiting for a response. On HTTP/2 or HTTP/3, those requests can share one connection.

## Lazy responses and manual scheduling

With `Session(multiplexed=True)`, calls to `session.get()` can return *lazy* responses. You decide when to wait for them. Niquests negotiates the HTTP version with the server.

<div class="guide-diagram" data-chart="multiplexing" markdown="1">

**Two requests on one connection**

- **Sequential** The client waits for the slow response before sending the fast request.
- **Multiplexed** Both requests are in flight together. The fast response can finish first, even though its request started second.

</div>

### Submit requests

The first endpoint waits a second before replying. Send the second request while the first is still in flight. You can check `response.lazy` without waiting for the response.

=== "Sync"

    ```{.python .record-multiplexing}
    from niquests import Session

    base = "https://httpbingo.org"
    with Session(multiplexed=True) as session:
        # Start both requests before waiting.
        slow = session.get(base + "/delay/1")
        fast = session.get(base + "/get")
        print("Pending", slow.lazy, fast.lazy)

        # Use the fast response right away.
        session.gather(fast)
        print("Fast", fast.status_code)
        session.gather(slow)
        print("Slow", slow.status_code)
    ```

=== "Async"

    ```{.python .record-multiplexing_async}
    import asyncio
    from niquests import AsyncSession


    async def main():
        base = "https://httpbingo.org"
        async with AsyncSession(multiplexed=True) as session:
            slow = await session.get(base + "/delay/1")
            fast = await session.get(base + "/get")
            print("Pending", slow.lazy, fast.lazy)

            # Use the fast response right away.
            await session.gather(fast)
            print("Fast", fast.status_code)
            await session.gather(slow)
            print("Slow", slow.status_code)


    asyncio.run(main())
    ```

Select **Replay** on the Sync tab. Both responses start out pending. Passing `fast` to `gather()` lets you use its result while the slower request is still in flight.

### Resolve all responses

`s.gather()` resolves all pending responses on a sync session. Use `await s.gather()` with an async session. The method updates the original response objects in place and returns `None`. An empty `s.gather(*batch)` also drains the session, so guard empty batches if other calls are pending.

### Resolve selected responses

Pass one or more lazy responses to `gather` to resolve only those promises:

=== "Sync"

    ```{.python .record-gather-one}
    from niquests import Session

    with Session(multiplexed=True) as s:
        responses = [
            s.get("https://httpbingo.org/delay/1"),
            s.get("https://httpbingo.org/get"),
        ]
        s.gather(responses[0])
        print(responses[0].status_code)
        print("Other response still lazy", responses[1].lazy)

        s.gather(responses[1])
        print(responses[1].status_code)
    ```

=== "Async"

    ```{.python .record-gather-one_async}
    import asyncio
    from niquests import AsyncSession


    async def main():
        async with AsyncSession(multiplexed=True) as s:
            responses = [
                await s.get("https://httpbingo.org/delay/1"),
                await s.get("https://httpbingo.org/get"),
            ]
            await s.gather(responses[0])
            print(responses[0].status_code)
            print("Other response still lazy", responses[1].lazy)

            await s.gather(responses[1])
            print(responses[1].status_code)


    asyncio.run(main())
    ```

This allows application code to choose the order in which promise-backed
responses are resolved.

### Implicit resolution in synchronous code

In synchronous code, directly accessing response data implicitly resolves that
response:

```{.python .record-resolve-on-access}
from niquests import Session

with Session(multiplexed=True) as s:
    response = s.get("https://httpbingo.org/delay/1")
    print(response.status_code)  # Resolves this response first.
```

!!! note

    Implicit resolution can hide an `AttributeError` raised by a response hook.
    If you use response hooks, call `s.gather(response)` before accessing
    attributes such as `response.status_code` so the exception reaches your code.

This implicit behavior is intentionally unavailable for non-awaitable
attributes on a lazy `AsyncResponse`, because blocking there
would stall the event loop. Resolve it explicitly with `await s.gather(...)`.

### Scheduling limits with `max_fetch`

Both session types expose
`gather(*responses, max_fetch=None)`.
`max_fetch` limits how many available promises each mounted adapter resolves
during that call.

Use `max_fetch` to process results in stages. Check `response.lazy` before using each response. This example submits two requests, resolves at most one on the HTTPS adapter and gathers the rest. On HTTP/1.1 both responses may already be available.

=== "Sync"

    ```{.python .record-partial-gather}
    from niquests import Session

    with Session(base_url="https://httpbingo.org", multiplexed=True) as s:
        responses = [s.get("/get"), s.get("/uuid")]
        s.gather(max_fetch=1)
        print("Ready", sum(not r.lazy for r in responses))
        s.gather()
        print([r.status_code for r in responses])
    ```

=== "Async"

    ```{.python .record-partial-gather_async}
    import asyncio
    from niquests import AsyncSession


    async def main():
        async with AsyncSession(base_url="https://httpbingo.org", multiplexed=True) as s:
            responses = [await s.get("/get"), await s.get("/uuid")]
            await s.gather(max_fetch=1)
            print("Ready", sum(not r.lazy for r in responses))
            await s.gather()
            print([r.status_code for r in responses])


    asyncio.run(main())
    ```

## Async lazy responses and manual scheduling

`AsyncSession(multiplexed=True)` uses the same manual response scheduling
described above. It does not enable HTTP/2 or HTTP/3 multiplexing; protocol
negotiation remains automatic.

For a batch of requests to the same HTTP/2 or HTTP/3 origin, try submitting
them in a loop with `multiplexed=True`. Each `await s.get(...)` can return
a lazy response while earlier exchanges are still in flight. One
`await s.gather()` then resolves the outstanding responses:

```{.python .record-lazy-batch}
import asyncio
from niquests import AsyncSession

async def main() -> None:
    async with AsyncSession(multiplexed=True) as s:
        responses = [
            await s.get("https://httpbingo.org/delay/1") for _ in range(3)
        ]
        print("Pending", [response.lazy for response in responses])

        await s.gather()
        assert all(response.lazy is False for response in responses)
        print([r.status_code for r in responses])

if __name__ == "__main__":
    asyncio.run(main())
```

This pattern avoids creating a separate asyncio task for every request.
For independent requests to several origins or HTTP/1.1 servers, start with
[ordinary async requests with `asyncio.gather()`](async.md). When
comparing the two approaches, time the full batch through response resolution
and body consumption.

!!! warning "Gather before reading async responses"

    Call `await session.gather()` before reading attributes such as `status_code` on a lazy response. Accessing an attribute cannot await network I/O. With `stream=True`, gather the response first, then iterate over its body asynchronously.

## Next steps

- [Send requests concurrently](async.md)
- [Size a connection pool](pooling.md)
- [Watch 100 requests share a pool](../tools/architecture.md#scheduler)
- [Check 20 package versions](../cookbook/multiplex.md)
- [Process responses as they arrive](../cookbook/as-completed.md)
- [Session API](../api/sessions.md)
