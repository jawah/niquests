# Process 1,000 URLs with a fixed number of workers { #fetch-1000-urls-with-bounded-concurrency }

Check 1,000 order records with just 12 workers. The sample API runs inside the script, so the batch never reaches a public server. Use Python 3.11 or later for `TaskGroup`.

```sh
pip install niquests fastapi
```

```{.python .record-bounded-concurrency}
import asyncio
from fastapi import FastAPI
from niquests import AsyncSession

app = FastAPI()


@app.get("/orders/{number}")
async def order(number: int):
    await asyncio.sleep(0.01)
    return {"id": number, "shipped": number % 2 == 0}


async def worker(session, urls):
    shipped = 0
    for url in urls:
        response = await session.get(url)
        response.raise_for_status()
        shipped += response.json()["shipped"]
    return shipped


async def main():
    urls = (f"/orders/{i}" for i in range(1000))
    async with AsyncSession(app=app, timeout=10) as session:
        async with asyncio.TaskGroup() as group:
            workers = [group.create_task(worker(session, urls)) for _ in range(12)]
        print(sum(task.result() for task in workers), "orders shipped")


asyncio.run(main())
```

## Why share an iterator?

You should see `500 orders shipped`. Each worker takes the next URL from the same iterator when it finishes its previous request. Changing the worker count changes how many requests can be in flight, while the result stays the same.

For a real API, replace `app=app` with `base_url` and supply your own URL iterator. Choose a worker count that fits your service. A connection pool can reuse sockets, but multiple HTTP/2 or HTTP/3 requests can share one socket. A worker limit still bounds the number of active requests.

[Pool sizing](../guide/pooling.md) · [Check a short list](availability.md)
