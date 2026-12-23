# Check 20 package versions without asyncio

Before updating a project, look up the latest release of each dependency on PyPI. Submit all the lookups first, then resolve the responses together.

```{.python .record-multiplex}
from niquests import Session

packages = [
    "niquests", "urllib3-future", "qh3", "wassima", "charset-normalizer",
    "h11", "jh2", "wsproto", "idna", "certifi",
    "packaging", "build", "wheel", "tomli", "tomli-w",
    "httpx", "httpcore", "sniffio", "anyio", "requests",
]

with Session(base_url="https://pypi.org", multiplexed=True, timeout=15) as pypi:
    responses = [pypi.get(f"/pypi/{name}/json") for name in packages]
    pypi.gather()

    for response in responses:
        response.raise_for_status()
        info = response.json()["info"]
        print(info["name"], info["version"])
```

## Why gather here?

You should see 20 package names and versions in the order you requested them. Change the list to check your own dependencies.

With `multiplexed=True`, HTTP/2 and HTTP/3 can carry several requests on the same connection. Reading a status or body inside the submission loop would wait too early. `pypi.gather()` resolves pending responses in place. HTTP/1.1 connections fall back to ordinary requests.

[How multiplexing works](../guide/multiplexing.md) · [Use the first available response](as-completed.md)
