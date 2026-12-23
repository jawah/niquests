# Uploads and progress

## Streaming uploads

Pass a binary file as `data` to upload it in chunks. This example writes a short sample to a temporary file and rewinds it before sending.

```{.python .record-file-stream}
from tempfile import TemporaryFile
import niquests

with TemporaryFile("w+b") as file:
    file.write(b"Hello, Niquests!")
    file.seek(0)
    r = niquests.post("https://httpbingo.org/post", data=file)
    print(r.status_code, r.json()["data"])
```

## Async streaming uploads

Use an async file manager such as [aiofile](https://pypi.org/project/aiofile/) to keep file reads off the event loop.

```{.python .record-file-stream_async}
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
import aiofile
import niquests


async def main():
    with TemporaryDirectory() as directory:
        path = Path(directory) / "message.txt"
        async with aiofile.async_open(path, "wb") as file:
            await file.write(b"Hello, Niquests!")
        async with aiofile.async_open(path, "rb") as file:
            r = await niquests.apost("https://httpbingo.org/post", data=file)
            print(r.status_code, r.json()["data"])


asyncio.run(main())
```

## Chunk-encoded requests

Pass a generator or another iterator without a known length to stream a request body. HTTP/1.1 uses chunked transfer encoding. HTTP/2 and HTTP/3 carry the data in frames.

=== "Sync"

    ```{.python .record-upload-generator}
    import niquests

    def gen():
        yield b'hi'
        yield b'there'

    r = niquests.post('https://httpbingo.org/post', data=gen())
    print(r.status_code)
    ```

=== "Async"

    ```{.python .record-upload-generator_async}
    import asyncio
    import niquests


    async def main():
        async def gen():
            yield b'hi'
            yield b'there'

        r = await niquests.apost('https://httpbingo.org/post', data=gen())
        print(r.status_code)


    asyncio.run(main())
    ```

For responses, set `stream=True` and pass `chunk_size=None` to `iter_content()` to use the transport’s read sizes. A single read can span multiple server writes.

=== "Sync"

    ```{.python .play}
    import niquests

    url = "https://httpbingo.org/stream-bytes/8192"
    with niquests.get(url, stream=True) as response:
        for chunk in response.iter_content(chunk_size=None):
            print(len(chunk))
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests


    async def main():
        url = "https://httpbingo.org/stream-bytes/8192"
        async with niquests.AsyncSession() as session:
            async with await session.get(url, stream=True) as response:
                async for chunk in await response.iter_content(chunk_size=None):
                    print(len(chunk))


    asyncio.run(main())
    ```

!!! note

    Since Niquests v3.7.1+ we support having async iterable passed down to `data=...` via your `AsyncSession`.

## POST multiple multipart-encoded files

You can send multiple files in one request. For example, suppose you want to
upload image files to an HTML form with a multiple file field 'images':

```html
<input type="file" name="images" multiple="true" required="true"/>
```

Set `files` to a list of `(form_field_name, file_info)` tuples. The in-memory
streams below keep the example self-contained; use context managers to close real files.

=== "Sync"

    ```{.python .play}
    import niquests
    from io import BytesIO

    with BytesIO(b'first image') as first, BytesIO(b'second image') as second:
        multiple_files = [
            ('images', ('foo.png', first, 'image/png')),
            ('images', ('bar.png', second, 'image/png')),
        ]
        response = niquests.post('https://httpbingo.org/post', files=multiple_files)
    print(response.json()["files"])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests
    from io import BytesIO


    async def main():
        async with niquests.AsyncSession() as session:
            with BytesIO(b'first image') as first, BytesIO(b'second image') as second:
                multiple_files = [
                    ('images', ('foo.png', first, 'image/png')),
                    ('images', ('bar.png', second, 'image/png')),
                ]
                response = await session.post(
                    'https://httpbingo.org/post', files=multiple_files
                )
        print(response.json()["files"])


    asyncio.run(main())
    ```

!!! warning

    It is recommended that you open files in binary
    mode. Errors may occur if you open the file in *text mode*.
    Multipart encoding requires byte-accurate lengths and content.

## Track upload progress

You may use the `on_upload` hook to track the upload progress of a request.
The callable receives a `PreparedRequest` with an
`upload_progress` property.

!!! note

    `upload_progress` is a
    `TransferProgress` instance.

For example:

=== "Sync"

    ```{.python .record-upload-hook}
    import niquests

    def track(req, **kwargs):
        progress = req.upload_progress
        if progress.is_completed:
            print("Uploaded", progress.total, "bytes")

    with niquests.Session() as s:
        s.post("https://httpbingo.org/post", data=b"foo" * 32_768, hooks={"on_upload": [track]})
    ```

=== "Async"

    ```{.python .record-upload-hook_async}
    import asyncio
    import niquests


    async def main():
        async def track(req, **kwargs):
            progress = req.upload_progress
            if progress.is_completed:
                print("Uploaded", progress.total, "bytes")

        async with niquests.AsyncSession() as s:
            await s.post("https://httpbingo.org/post", data=b"foo" * 32_768, hooks={"on_upload": [track]})


    asyncio.run(main())
    ```

!!! note

    The `tqdm` library can render this information as a progress bar.

`upload_progress` contains the following properties:

- **percentage** (optional): Percentage expressed as a float from 0 to 100.
- **content_length** (optional): Expected byte count; it may be unset for iterators.
- **total**: Number of bytes sent to the remote peer.
- **is_completed**: Whether the transfer ended.
- **any_error**: Whether an error occurred during the transfer, including an early response.

## Next steps

- [Submit a form with a file](../cookbook/form.md)
- [Add an upload progress bar](../cookbook/upload.md)
- [Send form data or JSON](bodies.md)
- [Stream a download](streaming.md)
- [Configuration API](../api/configuration.md)
