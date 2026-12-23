# Compare four ways to send the same requests

Three independent calls each spend about one second waiting on the server. Try the same workload sequentially, with threads, with asyncio and with Niquests multiplexing.

```{.python .record-compare}
import asyncio
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
from niquests import AsyncSession, Session

urls = [f"https://httpbingo.org/delay/1?job={i}" for i in range(3)]


def report(label, start, responses):
    for response in responses:
        response.raise_for_status()
    print(label, round(perf_counter() - start, 2), "seconds")


async def concurrent():
    async with AsyncSession(timeout=10) as session:
        start = perf_counter()
        responses = await asyncio.gather(*(session.get(url) for url in urls))
        report("Asyncio", start, responses)


with Session(timeout=10) as session:
    start = perf_counter()
    report("Sequential", start, [session.get(url) for url in urls])

with Session(timeout=10) as session, ThreadPoolExecutor(max_workers=3) as pool:
    start = perf_counter()
    report("Threads", start, list(pool.map(session.get, urls)))

asyncio.run(concurrent())

with Session(multiplexed=True, timeout=10) as session:
    start = perf_counter()
    pending = [session.get(url) for url in urls]
    session.gather()
    report("Multiplexed", start, pending)
```

## Choose a model

Look at how much of the waiting time overlaps. Each run uses a fresh session and includes connection setup. Your network, the negotiated protocol and the public server affect the numbers.

- Use sequential calls when the next request depends on the last response.
- Use threads to overlap blocking calls in existing synchronous code.
- Use `AsyncSession` when your application already has an event loop.
- Use `multiplexed=True` for independent requests in synchronous code when the server supports HTTP/2 or HTTP/3.

[Async sessions](../guide/async.md) · [Multiplexing](../guide/multiplexing.md)
