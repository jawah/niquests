# Process a JSON Lines feed as it arrives

Count records and keep the latest ID without collecting the entire response in a list. HTTPBingo sends one JSON object per line. Start with 100 records and use the same loop for a larger feed.

=== "Sync"

    ```{.python .play}
    import json
    from niquests import Session

    count = 0
    last_id = None
    with Session(timeout=15) as session:
        with session.get("https://httpbingo.org/stream/100", stream=True) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if line:
                    last_id = json.loads(line)["id"]
                    count += 1

    print(count, "records, last ID", last_id)
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import json
    from niquests import AsyncSession


    async def main():
        count = 0
        last_id = None
        async with AsyncSession(timeout=15) as session:
            async with await session.get("https://httpbingo.org/stream/100", stream=True) as response:
                response.raise_for_status()
                async for line in response.iter_lines():
                    if line:
                        last_id = json.loads(line)["id"]
                        count += 1

        print(count, "records, last ID", last_id)


    asyncio.run(main())
    ```

## Check the result

Expect `100 records, last ID 99`. Replace the counter with the work you need to do for each record, such as storing it in a database.

`iter_lines()` handles records split across network chunks. This pattern needs newline-delimited JSON. A single JSON array needs a different parser. In the browser, buffering also depends on the browser’s networking API.

[Streaming responses](../guide/streaming.md) · [Process server-sent events](chat.md)
