# Run the same Python client in your browser and locally

Check the Python requirement of a package before adding it to your project. Run this in the browser, then download the same script and run it with Python.

=== "Sync"

    ```{.python .play}
    from niquests import Session

    package = "niquests"
    with Session(headers={"Accept": "application/json"}, timeout=15) as session:
        response = session.get(f"https://pypi.org/pypi/{package}/json")
        response.raise_for_status()
        info = response.json()["info"]
        print(info["name"], info["version"])
        print("Requires Python", info["requires_python"])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    from niquests import AsyncSession


    async def main():
        package = "niquests"
        async with AsyncSession(headers={"Accept": "application/json"}, timeout=15) as session:
            response = await session.get(f"https://pypi.org/pypi/{package}/json")
            response.raise_for_status()
            info = response.json()["info"]
            print(info["name"], info["version"])
            print("Requires Python", info["requires_python"])


    asyncio.run(main())
    ```

## Try another package

Change `package` to `"fastapi"` or `"flask"`. Both runtimes read the version and Python requirement from PyPI. The browser runs your Python in a Pyodide worker. Use the Async tab if your browser lacks synchronous call support.

The session sets only `Accept` and leaves the user agent to the browser. This avoids an extra cross-origin header check in WebKit. The browser also manages TLS and DNS. For transport settings and connection details, run the downloaded script locally.

[Python in the browser](../guide/pyodide.md) · [Open the playground](../playground/index.md)
