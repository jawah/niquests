# HTTP methods

Choose the method that describes the operation. For example, use `get()` to retrieve a resource, `head()` to inspect its headers and `post()` to submit data.

## HTTP verbs

Niquests provides helpers for GET, OPTIONS, HEAD, POST, PUT, PATCH, DELETE, and
QUERY. The examples below use HTTPBingo’s `/anything` endpoint, which echoes your request so you can inspect the method, headers and body.

### Retrieving and inspecting a resource

Pass query parameters in `params`. The example checks the method and query string echoed by the server, then uses HEAD to fetch the headers and OPTIONS to inspect the endpoint.

=== "Sync"

    ```{.python .play}
    import niquests

    url = "https://httpbingo.org/anything"
    response = niquests.get(url, params={"page": 1})

    payload = response.json()
    assert response.status_code == 200
    assert payload["method"] == "GET"
    assert payload["args"] == {"page": ["1"]}

    head_response = niquests.head(url)
    assert head_response.status_code == 200
    assert head_response.content == b""

    options_response = niquests.options(url)
    assert options_response.status_code == 200
    print(payload["args"])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests


    async def main():
        url = "https://httpbingo.org/anything"
        response = await niquests.aget(url, params={"page": 1})

        payload = response.json()
        assert response.status_code == 200
        assert payload["method"] == "GET"
        assert payload["args"] == {"page": ["1"]}

        head_response = await niquests.ahead(url)
        assert head_response.status_code == 200
        assert head_response.content == b""

        options_response = await niquests.aoptions(url)
        assert options_response.status_code == 200
        print(payload["args"])


    asyncio.run(main())
    ```

HEAD asks for the same metadata as GET but omits the response body, making it useful
when headers are sufficient. OPTIONS asks about communication options for a resource.
A server may advertise supported methods in an `Allow` header, but many APIs provide
little or no OPTIONS metadata; consult the target API rather than assuming that header
will be present.

### Submitting and modifying representations

POST submits a representation, PUT conventionally replaces the state at a target URI,
PATCH describes a partial modification, and DELETE requests removal. Here httpbingo
only echoes each request. It lets us verify the method and JSON body without performing
those operations against a third-party API.

=== "Sync"

    ```{.python .play}
    import niquests

    url = "https://httpbingo.org/anything"

    response = niquests.post(url, json={"name": "draft"})
    assert response.json()["method"] == "POST"
    assert response.json()["json"] == {"name": "draft"}

    response = niquests.put(
        url,
        json={"name": "replacement", "enabled": True},
    )
    assert response.json()["method"] == "PUT"
    assert response.json()["json"] == {
        "name": "replacement",
        "enabled": True,
    }

    response = niquests.patch(url, json={"enabled": False})
    assert response.json()["method"] == "PATCH"
    assert response.json()["json"] == {"enabled": False}

    response = niquests.delete(url)
    assert response.json()["method"] == "DELETE"
    print(response.json()["method"])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests


    async def main():
        url = "https://httpbingo.org/anything"

        response = await niquests.apost(url, json={"name": "draft"})
        assert response.json()["method"] == "POST"
        assert response.json()["json"] == {"name": "draft"}

        response = await niquests.aput(
            url,
            json={"name": "replacement", "enabled": True},
        )
        assert response.json()["method"] == "PUT"
        assert response.json()["json"] == {
            "name": "replacement",
            "enabled": True,
        }

        response = await niquests.apatch(url, json={"enabled": False})
        assert response.json()["method"] == "PATCH"
        assert response.json()["json"] == {"enabled": False}

        response = await niquests.adelete(url)
        assert response.json()["method"] == "DELETE"
        print(response.json()["method"])


    asyncio.run(main())
    ```

The target API defines what a submitted representation means. In particular, POST does
not always create a resource, PUT is not necessarily accepted for every target, and a
PATCH document must use a format understood by the server.

### Querying with a request body

QUERY is a safe, idempotent method for queries that are too large or structured to fit
comfortably in a URL. Unlike GET, it permits a request body while retaining retrieval
semantics. The server must explicitly support it.

=== "Sync"

    ```{.python .play}
    import niquests

    response = niquests.query(
        "https://httpbingo.org/anything",
        json={"status": "active", "limit": 10},
    )

    payload = response.json()
    assert payload["method"] == "QUERY"
    assert payload["json"] == {"status": "active", "limit": 10}
    print(payload["method"], payload["json"])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests


    async def main():
        response = await niquests.aquery(
            "https://httpbingo.org/anything",
            json={"status": "active", "limit": 10},
        )

        payload = response.json()
        assert payload["method"] == "QUERY"
        assert payload["json"] == {"status": "active", "limit": 10}
        print(payload["method"], payload["json"])


    asyncio.run(main())
    ```

HTTP classifies methods by whether they are *safe* (intended only to retrieve or inspect
state) and *idempotent* (repeating the same request has the same intended effect as
sending it once):

| Method | Safe | Idempotent | Typical purpose |
| --- | --- | --- | --- |
| GET | Yes | Yes | Retrieve a representation |
| HEAD | Yes | Yes | Retrieve response metadata |
| OPTIONS | Yes | Yes | Discover communication options |
| QUERY | Yes | Yes | Submit a structured retrieval query |
| POST | No | No | Submit data for resource-specific processing |
| PUT | No | Yes | Replace state at the target URI |
| PATCH | No | No | Apply a partial modification |
| DELETE | No | Yes | Request removal of a resource |

These are protocol semantics, not guarantees that a server implements a method correctly
or accepts it for a particular resource. Always follow the target API's contract.

## Custom verbs

From time to time you may be working with a server that, for whatever reason,
allows or requires HTTP methods not covered above. For example, some WebDAV servers
support MKCOL. Use the general request method. The WSGI and ASGI apps below echo the verb so you can test it in memory.

=== "Sync"

    ```{.python .play}
    from niquests import Session

    def app(environ, start_response):
        start_response("201 Created", [("Content-Type", "text/plain")])
        return [environ["REQUEST_METHOD"].encode()]

    with Session(app=app) as session:
        response = session.request("MKCOL", "/documents/")
        print(response.status_code, response.text)
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    from niquests import AsyncSession


    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 201, "headers": []})
        await send({"type": "http.response.body", "body": scope["method"].encode()})


    async def main():
        async with AsyncSession(app=app) as session:
            response = await session.request("MKCOL", "/documents/")
            print(response.status_code, response.text)


    asyncio.run(main())
    ```

This supports any method implemented by the target server.

## Next steps

- [Send form data or JSON](bodies.md)
- [Inspect a response](responses.md)
- [Request functions](../api/functions.md)
