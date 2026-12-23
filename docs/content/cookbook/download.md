# Download the latest Niquests wheel with a progress bar

Ask PyPI for the current release, then stream its Python wheel to the current directory. The script downloads the file without installing it.

```sh
pip install niquests tqdm
```

=== "Sync"

    ```{.python .record-download}
    from pathlib import Path
    from niquests import Session
    from tqdm import tqdm

    with Session(timeout=30) as session:
        release = session.get("https://pypi.org/pypi/niquests/json")
        release.raise_for_status()
        files = release.json()["urls"]
        wheel = next(item for item in files if item["packagetype"] == "bdist_wheel")
        path = Path(wheel["filename"]).name

        with session.get(wheel["url"], stream=True) as response:
            response.raise_for_status()
            with open(path, "xb") as file, tqdm(total=wheel["size"], unit="B", unit_scale=True) as bar:
                for block in response.iter_content(64 * 1024):
                    bar.update(file.write(block))

    print("Saved", path)
    ```

=== "Async"

    ```{.python .record-download_async}
    import asyncio
    from pathlib import Path
    from niquests import AsyncSession
    from tqdm import tqdm


    async def main():
        async with AsyncSession(timeout=30) as session:
            release = await session.get("https://pypi.org/pypi/niquests/json")
            release.raise_for_status()
            files = release.json()["urls"]
            wheel = next(item for item in files if item["packagetype"] == "bdist_wheel")
            path = Path(wheel["filename"]).name

            async with await session.get(wheel["url"], stream=True) as response:
                response.raise_for_status()
                with open(path, "xb") as file, tqdm(total=wheel["size"], unit="B", unit_scale=True) as bar:
                    async for block in await response.iter_content(64 * 1024):
                        bar.update(file.write(block))

        print("Saved", path)


    asyncio.run(main())
    ```

## Check the download

You’ll see a progress bar and the versioned `.whl` filename. PyPI supplies the total size. The progress bar counts the bytes written to disk.

Run in an empty directory. The `xb` mode refuses to overwrite an existing file. For your own downloads, use `total=None` when the size is unknown.

[Streaming downloads](../guide/streaming.md) · [Resume a download](resume.md) · [Download files in parallel](parallel-downloads.md)
