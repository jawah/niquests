# Resume an interrupted download with HTTP ranges { #resume-a-download }

Try a resume without having to interrupt a running script. Fetch the first 1,024 bytes of the Niquests wheel, then ask PyPI for just the missing bytes. A temporary file keeps the experiment separate from your downloads.

```{.python .record-resume}
from tempfile import TemporaryFile
from niquests import Session

with Session(timeout=30, headers={"Accept-Encoding": "identity"}) as session:
    release = session.get("https://pypi.org/pypi/niquests/json")
    release.raise_for_status()
    files = release.json()["urls"]
    wheel = next(item for item in files if item["packagetype"] == "bdist_wheel")
    url, size = wheel["url"], wheel["size"]

    with TemporaryFile() as file:
        first = session.get(url, headers={"Range": "bytes=0-1023"})
        first.raise_for_status()
        tag = first.headers.get("ETag", "")
        if first.status_code != 206 or not tag.startswith('"'):
            raise ValueError("Expected a partial response with a strong ETag")
        if first.headers["Content-Range"] != f"bytes 0-1023/{size}" or len(first.content) != 1024:
            raise ValueError("Unexpected first range")
        offset = file.write(first.content)
        print("Paused at", offset)

        headers = {"Range": f"bytes={offset}-", "If-Range": tag}
        with session.get(url, headers=headers, stream=True) as rest:
            rest.raise_for_status()
            if rest.status_code != 206 or rest.headers.get("ETag") != tag:
                raise ValueError("File changed or range ignored. Restart the download.")
            if rest.headers["Content-Range"] != f"bytes {offset}-{size - 1}/{size}":
                raise ValueError("Unexpected resume offset")
            for block in rest.iter_content(64 * 1024):
                file.write(block)
        if file.tell() != size:
            raise ValueError("Incomplete download")
        print("Complete", size, "bytes")
```

## Why check both responses?

A `206` response identifies the range the server sent. A matching strong `ETag` helps confirm both pieces belong to the same file. If the server ignores the range and returns a full `200`, appending it would duplicate the first 1,024 bytes.

The temporary file closes automatically. For a transfer that survives a process restart, store the partial file, its original URL and its strong ETag together. Read the current file size to find the next byte.

[Stream a download](../guide/streaming.md) · [Download a wheel](download.md)
