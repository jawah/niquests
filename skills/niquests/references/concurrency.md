# Multiplexing and asyncio

Choose the scheduling API independently of the HTTP version. An ordinary `AsyncSession` can use several streams on a single HTTP/2 or HTTP/3 connection. `multiplexed=True` gives the caller control over **when Niquests resolves each response**.

| Workload | Start here |
| --- | --- |
| Request B needs a cursor, cookie or token from A | Resolve A before preparing B. Prefer an ordinary session. |
| Several independent reads in synchronous Python | `Session(multiplexed=True)` against an HTTP/2 or HTTP/3 peer. No event loop required. |
| Async client, independent calls, consume results as tasks finish | Ordinary `AsyncSession` with `asyncio.as_completed`, a task group or workers. |
| Small async batch, results needed together in input order | Ordinary `AsyncSession` and `await asyncio.gather(...)`. |
| Submit a slow report, then resolve a fast summary first | `multiplexed=True` and named `s.gather(summary)` on either session. |
| Show whichever response is ready first in sync code | On a dedicated multiplexed session, inspect `r.lazy` and collect with `s.gather(max_fetch=1)`. |

Use the ordinary client when the caller needs every response immediately. Avoid creating a session inside a task or wrapping sync calls in threads if the application already runs on asyncio. For a sync-only HTTP/1.1 application that needs overlap, consider a bounded thread pool.

## Defer in synchronous code

```python
from niquests import Session


def load_dashboard(origin, show_summary):
    with Session(base_url=origin, multiplexed=True, timeout=(3, 10)) as s:
        report = s.get("/report")
        summary = s.get("/summary")

        s.gather(summary)
        summary.raise_for_status()
        show_summary(summary.json())

        s.gather(report)
        report.raise_for_status()
        return report.json()
```

Both requests can be in flight when the summary is read. The callback can use it before the report completes. On HTTP/1.1 the first `get` can block. Use concurrent asyncio tasks if overlap across HTTP/1.1 connections is required.

## Process ready results in bounded windows

For small JSON results from one trusted origin, this owns its session and caps outstanding submissions. Process eager replies before asking the adapter to wait. Multiple results can be ready together. Preserve input positions even when a path occurs twice.

```python
from itertools import islice
from niquests import Session


def consume_ready(origin, paths, emit, *, window):
    if window < 1:
        raise ValueError("window must be positive")
    items = enumerate(paths)
    with Session(base_url=origin, multiplexed=True, timeout=(3, 10)) as s:
        while batch := list(islice(items, window)):
            pending = {i: s.get(path) for i, path in batch}
            while pending:
                ready = [i for i, r in pending.items() if not r.lazy]
                if not ready:
                    s.gather(max_fetch=1)
                    continue
                for i in ready:
                    r = pending.pop(i)
                    r.raise_for_status()
                    emit(i, r.json())
```

This Python 3.8+ example waits for the slowest result before submitting the next window. A fixed set of async workers can refill slots continuously. For large bodies, finish or close each stream while capacity is available. Submitting a whole batch of unread streams can stall a small pool.

## Ordinary async calls

Accept an existing ordinary `AsyncSession(base_url=origin)`. An async function that awaits each ordinary `get` in a loop serializes those calls. Schedule independent coroutines together.

```python
import asyncio


async def get_pair(session):
    left, right = await asyncio.gather(session.get("/left"), session.get("/right"))
    left.raise_for_status()
    right.raise_for_status()
    return left.json(), right.json()
```

`asyncio.gather` returns results in argument order. Other requests can still be running when one raises. Use `asyncio.as_completed` for small batches that should be processed as tasks finish. On failure or early exit cancel and join outstanding tasks before closing a session you own.

## Bound work for long inputs

On Python 3.11+ use `TaskGroup` to cancel and join siblings on failure. Here each worker takes one item at a time from the same synchronous iterator. A slow async sink applies backpressure. No task or result list grows with the input.

```python
import asyncio


async def consume_json(session, urls, emit, *, workers):
    if workers < 1:
        raise ValueError("workers must be positive")
    items = enumerate(urls)

    async def worker():
        for i, url in items:
            response = await session.get(url)
            response.raise_for_status()
            await emit(i, response.json())

    async with asyncio.TaskGroup() as group:
        for _ in range(workers):
            group.create_task(worker())
```

Pass an ordinary `AsyncSession` and an async `emit(index, value)`. The caller owns the session. Failures can surface as an `ExceptionGroup`. Allow cancellation to propagate. For a quota in requests per second, add an async limiter separately. A semaphore inside thousands of pre-created tasks limits active calls but still allocates those tasks.

## Deliberate async deferral

```python
from niquests import AsyncSession


async def load_dashboard_async(origin, show_summary):
    async with AsyncSession(base_url=origin, multiplexed=True, timeout=(3, 10)) as s:
        report = await s.get("/report")
        summary = await s.get("/summary")

        await s.gather(summary)
        summary.raise_for_status()
        show_summary(summary.json())

        await s.gather(report)
        report.raise_for_status()
        return report.json()
```

Here `await s.get(...)` can return a lazy response before its headers arrive. `show_summary` is an ordinary callback in both examples. After resolution the buffered `response.json()` is synchronous. With `stream=True`, gather resolves headers and the caller still owns an `AsyncResponse` to consume and close.

## Rules for gather

- Submit first. Inspect `r.lazy` without forcing the result. Calling `r.raise_for_status()`, accessing headers, logging the response or even `if r` too soon can block on sync or raise `MultiplexingError` on async.
- `s.gather(a, b)` resolves those objects in place on the submitting session. `s.gather()` drains all its pending responses. `s.gather(*batch)` with an empty list also drains everything. Guard empty batches, especially with a borrowed session.
- `s.gather(max_fetch=2)` limits a collection pass per adapter. It does not cap submissions. Check `r.lazy` again after partial collection. Submit finite windows when handling many responses.
- Await the same operations on `AsyncSession`. Passing responses to `asyncio.gather` is wrong. If you scheduled multiplexed request coroutines with `asyncio.gather`, their results can still need `await s.gather(*responses)`.
- For synchronous lazy responses, gather explicitly so a response hook's `AttributeError` reaches the caller. Handle errors at submission, resolution and body read. Keep the session open through all three.
