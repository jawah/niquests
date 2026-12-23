# Prepared requests { #preparing-a-request }

Inspect or change the headers and body that Niquests will send. Use `session.prepare_request()` to include session cookies and settings.

## Request and Response objects

Each request method builds a `Request`, prepares and sends it, then
returns a `Response`. The response contains the server's status,
headers, and body, and its `request` attribute is the
`PreparedRequest` that was actually sent.

=== "Sync"

    ```{.python .play}
    import niquests

    response = niquests.get('https://httpbingo.org/headers')
    print(response.headers['content-type'])
    print(response.request.method)
    print(response.request.headers['user-agent'])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests


    async def main():
        response = await niquests.aget('https://httpbingo.org/headers')
        print(response.headers['content-type'])
        print(response.request.method)
        print(response.request.headers['user-agent'])


    asyncio.run(main())
    ```

## Prepared requests

The `request` attribute of a response contains the `PreparedRequest` that Niquests sent. You can also prepare one yourself to inspect its URL, headers or body before sending any traffic.

```{.python .play}
from niquests import Request

req = Request("POST", "https://httpbingo.org/post", json={"item": 3})
prepared = req.prepare()
print(prepared.method, prepared.url)
print(prepared.headers["Content-Type"])
print(prepared.body)
```

### Prepare a request with session state

`Request.prepare()` works on the request alone. Call `session.prepare_request()` to include the session's URL prefix, headers, cookies and authentication. Both preparation methods are synchronous, even when the session is async.

Set the body on the `Request` **before** preparing it, so Niquests calculates the correct byte length. Here we add a header to the prepared request and inspect what the echo server received.

=== "Sync"

    ```{.python .play}
    from niquests import Request, Session

    with Session(base_url="https://httpbingo.org") as session:
        session.headers.update({"X-Client": "Niquests"})
        request = Request("POST", "/post", data=b"exact bytes")
        prepared = session.prepare_request(request)
        prepared.headers["X-Debug"] = "enabled"

        response = session.send(prepared, timeout=10)
        response.raise_for_status()
        print(prepared.headers["Content-Length"])
        print(response.json()["headers"]["X-Debug"])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    from niquests import Request, AsyncSession


    async def main():
        async with AsyncSession(base_url="https://httpbingo.org") as session:
            session.headers.update({"X-Client": "Niquests"})
            request = Request("POST", "/post", data=b"exact bytes")
            prepared = session.prepare_request(request)
            prepared.headers["X-Debug"] = "enabled"

            response = await session.send(prepared, timeout=10)
            response.raise_for_status()
            print(prepared.headers["Content-Length"])
            print(response.json()["headers"]["X-Debug"])


    asyncio.run(main())
    ```

### Include environment settings

The high-level `session.request()` handles environment settings for you. When sending a prepared request directly, merge the settings for the final URL to honor CA bundle overrides such as `REQUESTS_CA_BUNDLE`. Pass the result to `send()`.

=== "Sync"

    ```{.python .record-send-prepared}
    from niquests import Request, Session

    with Session() as session:
        request = Request("GET", "https://httpbingo.org/get")
        prepared = session.prepare_request(request)
        settings = session.merge_environment_settings(prepared.url, {}, None, None, None)
        response = session.send(prepared, timeout=10, **settings)
        print(response.status_code)
    ```

=== "Async"

    ```{.python .record-send-prepared_async}
    import asyncio
    from niquests import Request, AsyncSession


    async def main():
        async with AsyncSession() as session:
            request = Request("GET", "https://httpbingo.org/get")
            prepared = session.prepare_request(request)
            settings = session.merge_environment_settings(prepared.url, {}, None, None, None)
            response = await session.send(prepared, timeout=10, **settings)
            print(response.status_code)


    asyncio.run(main())
    ```

## Next steps

- [Share settings in a session](../user/advanced.md)
- [Mount a transport adapter](adapters.md)
- [Request and response API](../api/models.md)
