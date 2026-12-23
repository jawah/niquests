# Check several websites at once

Build a small status report with `asyncio.gather()`. One URL deliberately returns `503` so you can see how the report handles an unavailable service.

```{.python .play}
import asyncio
from niquests import AsyncSession, RequestException


async def check(session, url):
    try:
        response = await session.get(url)
        return response.status_code
    except RequestException as error:
        return type(error).__name__


async def main():
    urls = [
        "https://pypi.org/pypi/niquests/json",
        "https://httpbingo.org/status/200",
        "https://httpbingo.org/status/503",
    ]
    async with AsyncSession(headers={"Accept": "application/json"}, timeout=10) as session:
        results = await asyncio.gather(*(check(session, url) for url in urls))
        for url, result in zip(urls, results):
            print(result, url)


asyncio.run(main())
```

## Read the report

Expect two `200` responses and one `503`. A connection error or timeout appears next to the affected URL and the other checks continue. `asyncio.gather()` keeps results in input order.

Replace the URLs with your own health endpoints. In the browser, each destination must allow cross-origin requests. Run locally to check services that don’t.

[Async sessions](../guide/async.md) · [Limit a large batch](bounded-concurrency.md)
