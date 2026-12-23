# Quickstart

Send a request, read what the server received, then try changing it. You can run the examples here or [install Niquests](install.md) and follow along locally.

**Run** executes editable Python in your browser. **Replay** shows a recorded session for features such as [HTTP/3](../guide/http3.md). Hover over or tap underlined code for tips.

## Make a GET request { #make-a-request }

Press **Run** to send a GET request to HTTPBingo, a public test service. Use public data only.

=== "Sync"

    ```{.python .play .first-run}
    import niquests

    url = "https://httpbingo.org/get"
    r = niquests.get(url)
    print(r.status_code)
    print(r.json()["url"])
    ```

=== "Async"

    ```{.python .play .first-run}
    import asyncio
    import niquests


    async def main():
        url = "https://httpbingo.org/get"
        r = await niquests.aget(url)
        print(r.status_code)
        print(r.json()["url"])


    asyncio.run(main())
    ```

You should see the status code and the address that received your request.

```text
200
https://httpbingo.org/get
```

`r` is a [Response](../guide/responses.md). The server sent JSON, so `r.json()` gives you a Python dictionary. Replace `["url"]` with `["headers"]` and run the code again to inspect the request headers.

!!! tip "Running the async example"

    Copy the **Async** example into `hello.py` and run `python hello.py`. The last line starts the event loop. If you’re in a notebook with a running loop, use `await main()` on that line instead.

## Passing parameters in URLs

Pass a dictionary to `params`. Niquests encodes spaces and special characters, repeats a key for each item in a list and skips `None`. Try changing the second tag.

=== "Sync"

    ```{.python .play}
    import niquests

    params = {"q": "HTTP clients", "tag": ["async", "python"], "page": None}
    r = niquests.get("https://httpbingo.org/get", params=params)
    print(r.url)
    print(r.json()["args"])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests


    async def main():
        params = {"q": "HTTP clients", "tag": ["async", "python"], "page": None}
        r = await niquests.aget("https://httpbingo.org/get", params=params)
        print(r.url)
        print(r.json()["args"])


    asyncio.run(main())
    ```

## Send JSON

Use `json=` to serialize a Python object and set the content type. Call `raise_for_status()` before using the response so an HTTP error gets your attention.

=== "Sync"

    ```{.python .play}
    import niquests

    payload = {"name": "Niquests", "enabled": True}
    r = niquests.post("https://httpbingo.org/post", json=payload)
    r.raise_for_status()
    print(r.json()["json"])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests


    async def main():
        payload = {"name": "Niquests", "enabled": True}
        r = await niquests.apost("https://httpbingo.org/post", json=payload)
        r.raise_for_status()
        print(r.json()["json"])


    asyncio.run(main())
    ```

Use `data=` for HTML forms and `files=` for uploads. See [request bodies](../guide/bodies.md) for examples.

## Reuse a session

A session keeps settings across requests. On native Python it also manages a pool of connections. A context manager closes the session when you leave the block.

=== "Sync"

    ```{.python .play}
    import niquests

    with niquests.Session(base_url="https://httpbingo.org") as s:
        for path in ("/get", "/uuid"):
            r = s.get(path)
            r.raise_for_status()
            print(r.url, r.status_code)
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests


    async def main():
        async with niquests.AsyncSession(base_url="https://httpbingo.org") as s:
            for path in ("/get", "/uuid"):
                r = await s.get(path)
                r.raise_for_status()
                print(r.url, r.status_code)


    asyncio.run(main())
    ```

To run requests concurrently, see [async sessions](../guide/async.md) and [multiplexing](../guide/multiplexing.md).

## Send two requests at once

In the [playground](../playground/index.md?example=concurrent), run the **Asyncio requests** example to fetch two URLs without waiting for the first to finish. Then enter `responses[0].headers` in the console to inspect the first response.

## Other HTTP methods

Each function has an async counterpart with an `a` prefix. The corresponding methods on `Session` and `AsyncSession` share the same name.

| Method | Function | Async function | Typical use |
| --- | --- | --- | --- |
| GET | `get` | `aget` | Read a resource |
| HEAD | `head` | `ahead` | Inspect headers |
| POST | `post` | `apost` | Submit data |
| PUT | `put` | `aput` | Replace a resource |
| PATCH | `patch` | `apatch` | Change part of a resource |
| DELETE | `delete` | `adelete` | Remove a resource |
| OPTIONS | `options` | `aoptions` | Ask what the server supports |
| QUERY | `query` | `aquery` | Send a query in the request body |

[QUERY](https://www.rfc-editor.org/rfc/rfc10008.html) is safe and idempotent. See [HTTP methods](../guide/methods.md) for examples and the [function reference](../api/functions.md) for all parameters.

## Try your own request

[Convert a sample cURL command](../tools/curl.md) to Python or [migrate from HTTPX, aiohttp or Requests](../dev/migrate.md).

## Next steps

- [Share settings in a session](advanced.md)
- [Send requests concurrently](../guide/async.md)
- [Try a complete example](../cookbook/index.md)
- [Request functions](../api/functions.md)
