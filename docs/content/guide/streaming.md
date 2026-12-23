# Streaming downloads

<div class="guide-diagram" data-chart="streaming" markdown="1">

**How much of a download do you keep?**

- **Buffered** Reading `response.content` retains the entire body. This example uses a 64 KiB download.
- **Streamed** Process one 8 KiB chunk at a time and discard it before reading more. Saving the chunks in a list would retain the whole body again.

</div>

## Read a response in chunks { #body-content-workflow }

With `stream=True`, you can inspect headers before reading the body. Use `iter_content()` to process a large download in chunks. This example counts the bytes received without keeping the whole file in memory.

=== "Sync"

    ```{.python .play}
    import niquests

    url = "https://httpbingo.org/bytes/16384"
    with niquests.get(url, stream=True) as response:
        response.raise_for_status()
        total = 0
        for chunk in response.iter_content(8192):
            total += len(chunk)
        print(total)
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests


    async def main():
        url = "https://httpbingo.org/bytes/16384"
        async with niquests.AsyncSession() as session:
            async with await session.get(url, stream=True) as response:
                response.raise_for_status()
                total = 0
                async for chunk in await response.iter_content(8192):
                    total += len(chunk)
                print(total)


    asyncio.run(main())
    ```

The result should be `16384`. Change the chunk size and run it again. The total stays the same even if the number of reads changes.

!!! tip "Close a stream when you stop reading"

    A response context manager closes the stream even when you break out of a loop or an exception occurs. With HTTP/1.1, the connection stays occupied until the body is consumed or the response is closed. Outside a context manager, use `response.close()` or `await response.close()` in a `finally` block.

### Track download progress { #watch-a-download-progress }

This native example prints progress as data arrives. The server sends 64 KiB. Read sizes can vary, so count the bytes you actually receive.

```{.python .record-streaming}
import niquests

url = "https://httpbingo.org/stream-bytes/65536"
with niquests.get(url, stream=True) as response:
    response.raise_for_status()
    received = 0
    for block in response.iter_content(8192):
        received += len(block)
        print(f"{received:,} bytes received")
```

### Choose how to read the body

- To read the whole body, use `response.content` on a buffered or synchronous response. For an async stream, use `await response.content`.
- For a stream of lines, use `iter_lines()`.
- For [bytes before decompression](responses.md#raw-response-content), use `iter_raw()` with `stream=True` on native Python. `response.raw` exposes the underlying transport response.

You can check `Content-Length` before reading. The header may be absent, and it can describe compressed data. Count the bytes as you iterate if your application needs a size limit.

## Read newline-delimited JSON { #streaming-requests }

Use `stream=True` and `iter_lines()` to read a feed one JSON object at a time. Skip empty lines that the server sends to keep the connection open.

=== "Sync"

    ```{.python .play}
    import json
    import niquests

    r = niquests.get('https://httpbingo.org/stream/3', stream=True)

    for line in r.iter_lines():

        # filter out keep-alive new lines
        if line:
            decoded_line = line.decode('utf-8')
            print(json.loads(decoded_line)["id"])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import json
    import niquests


    async def main():
        async with niquests.AsyncSession() as s:
            r = await s.get('https://httpbingo.org/stream/3', stream=True)

            async for line in r.iter_lines():

                # filter out keep-alive new lines
                if line:
                    decoded_line = line.decode('utf-8')
                    print(json.loads(decoded_line)["id"])


    asyncio.run(main())
    ```

With `decode_unicode=True`, set a fallback encoding if the server omits it. Both `iter_lines()` and `iter_content()` use the response encoding.

=== "Sync"

    ```{.python .play}
    import niquests
    import json
    r = niquests.get('https://httpbingo.org/stream/3', stream=True)

    if r.encoding is None:
        r.encoding = 'utf-8'

    for line in r.iter_lines(decode_unicode=True):
        if line:
            print(json.loads(line))
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests
    import json


    async def main():
        async with niquests.AsyncSession() as s:
            r = await s.get('https://httpbingo.org/stream/3', stream=True)

            if r.encoding is None:
                r.encoding = 'utf-8'

            async for line in r.iter_lines(decode_unicode=True):
                if line:
                    print(json.loads(line))


    asyncio.run(main())
    ```

!!! warning

    Calling `iter_lines()` more than once can lose data. Create a single iterator and share it between the consumers.

    ```{.python .play}
    import json
    import niquests

    with niquests.get("https://httpbingo.org/stream/3", stream=True) as r:
        lines = r.iter_lines()
        first = next(lines)
        print("First", json.loads(first)["id"])
        for line in lines:
            print("Next", json.loads(line)["id"])
    ```

## Tracking raw download progress

With `stream=True`, `iter_content()` yields decoded bytes. To track the bytes transferred before decompression, check `response.download_progress`. It returns a `TransferProgress` object when the transport exposes byte counters and the response has a valid `Content-Length` header.

!!! note

    `download_progress` remains `None` when the transport cannot expose raw
    byte counts or the response length is unknown.

=== "Sync"

    ```{.python .record-raw-progress}
    import niquests

    url = "https://httpbingo.org/bytes/16384"
    with niquests.Session() as session:
        with session.get(url, stream=True) as response:
            for chunk in response.iter_content(4096):
                print("Decoded bytes in chunk", len(chunk))
                if response.download_progress is not None:
                    print("Transferred so far", response.download_progress.total)
    ```

=== "Async"

    ```{.python .record-raw-progress_async}
    import asyncio
    import niquests


    async def main():
        url = "https://httpbingo.org/bytes/16384"
        async with niquests.AsyncSession() as session:
            async with await session.get(url, stream=True) as response:
                async for chunk in await response.iter_content(4096):
                    print("Decoded bytes in chunk", len(chunk))
                    if response.download_progress is not None:
                        print("Transferred so far", response.download_progress.total)


    asyncio.run(main())
    ```

## Next steps

- [Process a JSON Lines feed](../cookbook/json-lines.md)
- [Resume an interrupted download](../cookbook/resume.md)
- [Subscribe to server events](sse.md)
- [Track an upload](uploads.md)
- [Request and response API](../api/models.md)
