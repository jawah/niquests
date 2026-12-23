# Use Niquests as a FastAPI dependency

Build a `/versions/{package}` endpoint that looks up a package on [PyPI](https://docs.pypi.org/api/json/). Each worker opens one `AsyncSession` at startup, reuses its connections across requests and closes it at shutdown.

**Requires Python 3.11+ and FastAPI 0.166.0+** for [lifespan dependencies](https://fastapi.tiangolo.com/advanced/lifespan/).

```sh
pip install niquests "fastapi>=0.166.0"
```

```{.python .record-fastapi-dependency}
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from niquests import AsyncSession, RequestException, Session

app = FastAPI()


async def get_pypi() -> AsyncIterator[AsyncSession]:
    async with AsyncSession(
        base_url="https://pypi.org", timeout=5, allow_incoming_cookies=False
    ) as pypi:
        yield pypi


PyPIClient = Annotated[AsyncSession, Depends(get_pypi, scope="lifespan")]


@app.get("/versions/{package}")
async def version(package: str, pypi: PyPIClient):
    try:
        response = await pypi.get(f"/pypi/{package}/json")
        if response.status_code == 404:
            raise HTTPException(404, "Package not found")
        response.raise_for_status()
        data = response.json()
    except RequestException as exc:
        raise HTTPException(502, "PyPI request failed") from exc

    match data:
        case {"info": {"version": str(release)}} if release:
            return {"version": release}
        case _:
            raise HTTPException(502, "Missing or invalid package version")


if __name__ == "__main__":
    # Call the FastAPI app in memory. Only the requests to PyPI use the network.
    with Session(app=app) as client:
        for package in ("niquests", "charset-normalizer"):
            result = client.get(f"/versions/{package}")
            result.raise_for_status()
            print(package, result.json()["version"])
```

## What to expect

Run `python fastapi-dependency.py`. You’ll see the latest version of each package. The versions can differ from the recording.

The route returns `404` for an unknown package and `502` if the request fails or PyPI returns an unusable response.

## How the session is shared

FastAPI calls `get_pypi` once at startup because the dependency uses `scope="lifespan"`. Use `pypi: PyPIClient` on any route that needs the same session. At shutdown, FastAPI resumes the generator after `yield` and exits the `async with` block.

The synchronous `Session(app=app)` drives the in-memory test. It starts the app on the first request and shuts it down when the block exits. The outbound requests to PyPI use the shared `AsyncSession`.

Keep user-specific headers on individual requests. Here, `allow_incoming_cookies=False` also prevents the shared session from saving cookies sent by PyPI.

!!! note "FastAPI before 0.166.0"

    Use a [lifespan context manager](https://fastapi.tiangolo.com/advanced/lifespan/#use-a-lifespan-context-manager) with `FastAPI(lifespan=lifespan)`. Open the session there, yield `{"pypi": pypi}` and return `request.state.pypi` from a regular dependency. Older versions can accept `scope="lifespan"` while still creating a session per request.

[Async sessions](../guide/async.md) · [Test a FastAPI endpoint](fastapi-test.md)
