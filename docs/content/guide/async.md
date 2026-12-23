# Async HTTP requests in Python { #async-and-concurrency }

## Send requests together { #async-session }

Use `niquests.AsyncSession` to send HTTP requests with Python’s `asyncio`. Reuse one session across tasks to share connections. For a buffered response, await the request and call `response.json()` directly. [Streaming](#asyncresponse-for-streams) changes how you read the body.

Use `asyncio.gather` to start several requests together. It returns the results in the same order as the arguments.

```{.python .play}
import asyncio
from niquests import AsyncSession


async def main():
    async with AsyncSession(base_url="https://httpbingo.org") as s:
        responses = await asyncio.gather(s.get("/uuid"), s.get("/get"))
        for response in responses:
            print(response.url, response.status_code)


asyncio.run(main())
```

`asyncio.run(main())` starts the event loop for a Python script. In a notebook or inside another async function, replace the last line with `await main()` to use the running loop.

Niquests uses `asyncio`. For a single request, use a top-level shortcut such as `aget()` or `apost()`. Each shortcut creates a temporary session. Keep an `AsyncSession` open to reuse connections across requests.

## AsyncResponse for streams

Pass `stream=True` to receive the headers first and decide when to read the body.

```{.python .play}
import asyncio
import niquests


async def main():
    async with niquests.AsyncSession() as s:
        r = await s.get("https://httpbingo.org/get", stream=True)

        async for chunk in await r.iter_content(16):
            print(chunk)


asyncio.run(main())
```

Or use `iter_lines`. It is an async generator, so iterate over it directly
without `await`:

```{.python .play}
import asyncio
import niquests


async def main():
    async with niquests.AsyncSession() as s:
        r = await s.get("https://httpbingo.org/get", stream=True)

        async for line in r.iter_lines():
            print(line)


asyncio.run(main())
```

To parse the complete JSON response, await `r.json()`.

```{.python .play}
import asyncio
import niquests


async def main():
    async with niquests.AsyncSession() as s:
        r = await s.get("https://httpbingo.org/get", stream=True)
        payload = await r.json()
        print(payload["url"])


asyncio.run(main())
```

With `stream=True`, `AsyncSession` returns an `AsyncResponse`. The following table shows where to use `await`.

| Operation | Usage |
| --- | --- |
| Read body data | `await r.content`, `await r.text` or `await r.json()` |
| Iterate over chunks | `async for chunk in await r.iter_content()` |
| Read raw chunks | `async for chunk in await r.iter_raw()` |
| Read lines | `async for line in r.iter_lines()` |
| Close a stream | `await r.close()` |

## Gather lazy responses

When [multiplexing](multiplexing.md), submit the requests first, then call `await s.gather()` before inspecting their status codes or headers.

```{.python .record-gather-streams}
import asyncio
from niquests import AsyncSession


async def main():
    async with AsyncSession(base_url="https://httpbingo.org", multiplexed=True) as s:
        responses = [await s.get(path, stream=True) for path in ("/bytes/64", "/bytes/128")]
        print("Pending", [r.lazy for r in responses])
        await s.gather()
        for response in responses:
            async with response:
                response.raise_for_status()
                size = 0
                async for chunk in await response.iter_content(16):
                    size += len(chunk)
                print(response.status_code, size, "bytes")


asyncio.run(main())
```

Accessing `response.status_code` on a pending `AsyncResponse` raises an error.

## Next steps

- [Process 1,000 URLs with a concurrency limit](../cookbook/bounded-concurrency.md)
- [Use Niquests as a FastAPI dependency](../cookbook/fastapi-dependency.md)
- [Schedule lazy responses](multiplexing.md)
- [Size a connection pool](pooling.md)
- [Session API](../api/sessions.md)
