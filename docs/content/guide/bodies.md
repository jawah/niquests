# Sending request bodies

## Send form data { #more-complicated-post-requests }

Pass a dictionary to `data` to send form fields. In this example, the server echoes the fields it received.

=== "Sync"

    ```{.python .play}
    import niquests

    payload = {'key1': 'value1', 'key2': 'value2'}
    r = niquests.post('https://httpbingo.org/post', data=payload)
    print(r.json()['form'])  # {'key1': ['value1'], 'key2': ['value2']}
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests


    async def main():
        payload = {'key1': 'value1', 'key2': 'value2'}
        r = await niquests.apost('https://httpbingo.org/post', data=payload)
        print(r.json()['form'])  # {'key1': ['value1'], 'key2': ['value2']}


    asyncio.run(main())
    ```

The `data` argument can also have multiple values for each key. This can be
done by making `data` either a list of tuples or a dictionary with lists
as values. This is particularly useful when the form has multiple elements that
use the same key:

=== "Sync"

    ```{.python .play}
    import niquests

    payload_tuples = [('key1', 'value1'), ('key1', 'value2')]
    r1 = niquests.post('https://httpbingo.org/post', data=payload_tuples)
    payload_dict = {'key1': ['value1', 'value2']}
    r2 = niquests.post('https://httpbingo.org/post', data=payload_dict)
    assert r1.json()['form'] == r2.json()['form']
    print(r1.json()["form"])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests


    async def main():
        payload_tuples = [('key1', 'value1'), ('key1', 'value2')]
        r1 = await niquests.apost('https://httpbingo.org/post', data=payload_tuples)
        payload_dict = {'key1': ['value1', 'value2']}
        r2 = await niquests.apost('https://httpbingo.org/post', data=payload_dict)
        assert r1.json()['form'] == r2.json()['form']
        print(r1.json()["form"])


    asyncio.run(main())
    ```

Passing a string to `data=` sends it directly. Here the client encodes JSON manually.

=== "Sync"

    ```{.python .play}
    import json
    import niquests

    url = 'https://httpbingo.org/post'
    payload = {'some': 'data'}
    r = niquests.post(url, data=json.dumps(payload))
    print(r.request.body)
    print(r.request.headers.get("Content-Type"))
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import json
    import niquests


    async def main():
        url = 'https://httpbingo.org/post'
        payload = {'some': 'data'}
        r = await niquests.apost(url, data=json.dumps(payload))
        print(r.request.body)
        print(r.request.headers.get("Content-Type"))


    asyncio.run(main())
    ```

When you pass the serialized string as `data=`, Niquests leaves the request’s `Content-Type` unset. Pass the dictionary as `json=` to encode it and set `Content-Type: application/json;charset=utf-8` automatically.

=== "Sync"

    ```{.python .play}
    import niquests

    url = "https://httpbingo.org/post"
    payload = {"name": "Niquests"}
    r = niquests.post(url, json=payload)
    print(r.request.headers["Content-Type"])
    print(r.json()["json"])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests


    async def main():
        url = "https://httpbingo.org/post"
        payload = {"name": "Niquests"}
        r = await niquests.apost(url, json=payload)
        print(r.request.headers["Content-Type"])
        print(r.json()["json"])


    asyncio.run(main())
    ```

The `json` parameter is ignored if non-empty `data` or `files` is passed.

### Custom JSON serialization

Use `json_encoder` to customize request-side JSON serialization. The encoder
is synchronous, even with async APIs, and must return `str` or `bytes`. For
example, [msgspec](https://jcristharif.com/msgspec/) can serialize supported
objects directly to bytes:

=== "Sync"

    ```{.python .record-msgspec}
    import msgspec
    import niquests

    class User(msgspec.Struct):
        name: str
        active: bool

    payload = User(name="Lina", active=True)
    encoder = msgspec.json.encode
    url = "https://httpbingo.org/post"
    r = niquests.post(url, json=payload, json_encoder=encoder)

    print(r.json()["json"])

    with niquests.Session(json_encoder=encoder) as session:
        r = session.post(url, json=payload)
        print(r.json()["json"])
    ```

=== "Async"

    ```{.python .record-msgspec_async}
    import asyncio
    import msgspec
    import niquests


    async def main():
        class User(msgspec.Struct):
            name: str
            active: bool

        payload = User(name="Lina", active=True)
        encoder = msgspec.json.encode
        url = "https://httpbingo.org/post"
        r = await niquests.apost(url, json=payload, json_encoder=encoder)

        print(r.json()["json"])

        async with niquests.AsyncSession(json_encoder=encoder) as session:
            r = await session.post(url, json=payload)
            print(r.json()["json"])


    asyncio.run(main())
    ```

Top-level calls create a temporary session, so `json_encoder` can be passed directly
to `post()`, `query()`,
`apost()`, or `aquery()`. A session-level
encoder applies to every request made through that session.

## POST multipart form data without a file

Since Niquests 3.1.2, you can override the default
`application/x-www-form-urlencoded` encoding and submit multipart form data
without a file:

=== "Sync"

    ```{.python .play}
    import niquests

    url = "https://httpbingo.org/post"
    payload = {"label": "example"}
    r = niquests.post(
        url, data=payload, headers={'Content-Type': 'multipart/form-data'}
    )
    print(r.json()["form"])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests


    async def main():
        url = "https://httpbingo.org/post"
        payload = {"label": "example"}
        r = await niquests.apost(
            url, data=payload, headers={'Content-Type': 'multipart/form-data'}
        )
        print(r.json()["form"])


    asyncio.run(main())
    ```

!!! note

    You can specify a boundary in the header value. Niquests reuses that
    boundary; otherwise, it generates one.

## POST a multipart-encoded file

Niquests makes it simple to upload multipart-encoded files:

=== "Sync"

    ```{.python .play}
    from io import BytesIO
    import niquests

    with BytesIO(b"item,count\napple,2\n") as report:
        files = {"file": ("report.csv", report)}
        r = niquests.post("https://httpbingo.org/post", files=files)
        print(r.json()["files"])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    from io import BytesIO
    import niquests


    async def main():
        with BytesIO(b"item,count\napple,2\n") as report:
            files = {"file": ("report.csv", report)}
            r = await niquests.apost("https://httpbingo.org/post", files=files)
            print(r.json()["files"])


    asyncio.run(main())
    ```

    !!! warning

        Opening a local file is blocking. Use an async file library
        when blocking file I/O is unsuitable for your application.

You can set the filename, content type, and headers explicitly:

=== "Sync"

    ```{.python .play}
    import niquests

    files = {"file": ("report.csv", b"item,count\napple,2\n", "text/csv", {"Expires": "0"})}
    r = niquests.post("https://httpbingo.org/post", files=files)
    print(r.json()["files"])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests


    async def main():
        files = {"file": ("report.csv", b"item,count\napple,2\n", "text/csv", {"Expires": "0"})}
        r = await niquests.apost("https://httpbingo.org/post", files=files)
        print(r.json()["files"])


    asyncio.run(main())
    ```

You can also send strings as files:

=== "Sync"

    ```{.python .play}
    import niquests

    url = "https://httpbingo.org/post"
    files = {'file': ('report.csv', 'some,data,to,send\nanother,row,to,send\n')}
    r = niquests.post(url, files=files)
    print(r.json()["files"])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests


    async def main():
        url = "https://httpbingo.org/post"
        files = {'file': ('report.csv', 'some,data,to,send\nanother,row,to,send\n')}
        r = await niquests.apost(url, files=files)
        print(r.json()["files"])


    asyncio.run(main())
    ```

For large multipart uploads, review [Requests-Toolbelt compatibility](../extensions/requests.md#requests-toolbelt) before choosing an encoder. See [upload multiple files](uploads.md#post-multiple-multipart-encoded-files) for a single request with several attachments.

## Next steps

- [Track an upload](uploads.md)
- [Work with HTTP headers](headers.md)
- [Request functions](../api/functions.md)
