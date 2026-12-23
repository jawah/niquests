# Download several files concurrently

Save PyPI metadata for three packages to separate JSON files. Each task streams one response to disk. This example uses Python 3.11 or later.

```{.python .record-parallel-downloads}
import asyncio
from pathlib import Path
from niquests import AsyncSession


async def download(session, name):
    path = Path(f"{name}.json")
    async with await session.get(f"/pypi/{name}/json", stream=True) as response:
        response.raise_for_status()
        with path.open("xb") as file:
            async for block in await response.iter_content(64 * 1024):
                file.write(block)
    print(path, path.stat().st_size, "bytes")


async def main():
    async with AsyncSession(base_url="https://pypi.org", timeout=30) as session:
        async with asyncio.TaskGroup() as group:
            for name in ("niquests", "qh3", "wassima"):
                group.create_task(download(session, name))


asyncio.run(main())
```

## Check the files

Run in an empty directory. You’ll get `niquests.json`, `qh3.json` and `wassima.json` in whichever order they finish. Open a file and look at `info.version` to find the current release.

The exclusive `xb` mode protects existing files. If one task fails, `TaskGroup` cancels its siblings. Check for partial files before retrying. For slow storage, move blocking writes off the event loop.

[Limit a larger batch](bounded-concurrency.md) · [Show a progress bar](download.md)
