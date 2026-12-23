# Streaming with Response and AsyncResponse

A normal `await s.get(url)` returns a buffered `Response`. Use `stream=True` on the request for incremental delivery. With `AsyncSession` this returns `AsyncResponse`, whose body readers use a different calling convention. If you also set `multiplexed=True`, gather the response before checking its status.

## Choose a reader

| Need | Sync | Async with `stream=True` |
| --- | --- | --- |
| Decoded bytes | `for b in r.iter_content(65536)` | `async for b in await r.iter_content(65536)` |
| Bytes before content decoding | `for b in r.iter_raw(65536)` | `async for b in await r.iter_raw(65536)` |
| Complete lines | `for line in r.iter_lines()` | `async for line in r.iter_lines()` |
| Entire text or JSON | `r.text` or `r.json()` | `await r.text` or `await r.json()` |

The missing `await` on `iter_lines()` is deliberate. It returns an async generator. Chunks can cut across lines, characters and JSON tokens. For NDJSON use one line iterator and validate each record. For SSE use the event extension. If a single line can be arbitrarily large, enforce a record-size limit while accumulating chunks.

Use one reader per response. Raw bytes may still be compressed and exclude transport framing. A progress indicator based on `Content-Length` can disagree with decoded byte counts. If the denominator is unknown, show bytes transferred. Read `r.trailers` only after consuming the body.

`r.iter_content(n, decode_unicode=True)` can yield text when an encoding is available. Set `r.encoding` first if the endpoint omits the charset and you know it. `r.iter_raw` reads the encoded representation on native streams. A browser may have already decoded it. Use `stream=True` from the start when encoded bytes matter.

`r.content` buffers the body. Finishing `iter_content` or `iter_raw` does not keep a second copy for later readers. Re-reading a consumed stream can raise `StreamConsumedError`. A response hook that reads the body changes what the caller receives.

For a large download, start with chunks such as 64 KiB and measure against the actual sink. For latency-sensitive lines or events prefer the matching reader. For many simultaneous transfers, limit the number of open responses as well as each transfer's buffers. An unbounded queue between the reader and writer defeats streaming.

## Bounded transfer

This function expects an ordinary `AsyncSession` and an async `write(chunk)` callback that consumes the complete chunk before returning. It accepts a complete 200 response. Define separate rules for ranges and redirects.

```python
async def copy_body(session, url, write, *, limit):
    if limit < 0:
        raise ValueError("limit must be nonnegative")
    total = 0
    async with await session.get(
        url, stream=True, timeout=(3, 20), allow_redirects=False
    ) as r:
        r.raise_for_status()
        if r.status_code != 200:
            raise ValueError(f"Expected a complete download, got {r.status_code}")
        async for part in await r.iter_content(65536):
            if total + len(part) > limit:
                raise ValueError("Decoded body exceeds the allowed size")
            await write(part)
            total += len(part)
    return total
```

This caps bytes passed to the sink. It does not impose a process memory ceiling or bound intermediate responses. Keep backpressure by awaiting each write. Use an asynchronous file API or move blocking writes off the event loop. With a sync session use `with s.get(..., stream=True) as r` and ordinary iteration.

For files, write to a temporary path and publish only after successful completion and any required integrity checks. Discard partial output on timeout, cancellation, write failure or truncation. Test a subsequent request on the same session. A read failure can occur after `raise_for_status()` has succeeded.

## Uploads and progress

- `s.post(url, data=file)` streams a binary file as the request body. For `AsyncSession` use an async file or async iterable of bytes. For a stream of unknown length let the transport select framing.
- `s.post(url, files={"photo": ("image.png", file, "image/png")})` selects multipart. For repeated fields pass a list of pairs. Niquests 3.21 reads multipart file parts during preparation. Passing `stream=True` changes **response** handling only.
- For upload progress attach `hooks={"on_upload": callback}`. The callback receives the prepared request and `**kwargs`. Inspect `request.upload_progress.total`, `content_length`, `percentage`, `is_completed` and `any_error`. Length and percentage may be unavailable. With `AsyncSession` define the hook using `async def`.
- With streamed responses inspect `r.download_progress` as you iterate. Its transfer count can differ from the decoded bytes you write. Inspect `r.trailers` at the end for fields sent after the body.

Keep handles open through completion. A 307 or 308, authentication challenge or transport retry can require replay. Use a seekable input when replay is intended. Pipes and one-shot generators may raise `UnrewindableBodyError`. Avoid consuming a body merely to inspect the prepared request.
