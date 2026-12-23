# HTTP headers { #headers-and-cookies }

## Custom headers

To add HTTP fields to a request, pass a dictionary to the
`headers` parameter.

The `Accept` header tells the server which response format you prefer.

=== "Sync"

    ```{.python .play}
    import niquests

    url = 'https://httpbingo.org/headers'
    headers = {'Accept': 'application/json'}

    r = niquests.get(url, headers=headers)
    print(r.json()["headers"]["Accept"])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests


    async def main():
        url = 'https://httpbingo.org/headers'
        headers = {'Accept': 'application/json'}

        r = await niquests.aget(url, headers=headers)
        print(r.json()["headers"]["Accept"])


    asyncio.run(main())
    ```

Niquests may set or replace some headers when preparing a request.

- On the initial request, Niquests looks for [netrc credentials](../user/authentication.md#netrc-authentication) only when environment settings are enabled and neither the session nor the request supplies authentication or an `Authorization` header.
- A redirect to a different host removes the previous host’s `Authorization` header.
- Credentials in the proxy URL take precedence over a custom `Proxy-Authorization` header.
- Niquests sets `Content-Length` when it can determine the body length.

Use strings or bytes for header values. Although Unicode values
are permitted, header values should generally be representable in Latin-1.

## Response headers

Read response fields from `r.headers`. HTTP field names are [case-insensitive](https://www.rfc-editor.org/rfc/rfc9110.html). Both lookups return the same value.

```{.python .play}
import niquests

r = niquests.get("https://httpbingo.org/get")
print(r.headers["Content-Type"])
print(r.headers.get("content-type"))
```

The server can send some fields multiple times with different values. Niquests
combines fields whose grammar permits comma-separated values so they can be
represented in one mapping. Fields such as `Set-Cookie`, which cannot be
safely combined this way, are handled separately by the underlying response and
cookie APIs.

Use `r.oheaders` to inspect structured fields. Here the server returns a media type and a character encoding in a single header.

```{.python .record-structured-headers}
import niquests

r = niquests.get("https://httpbingo.org/response-headers", params={
    "Content-Type": "text/plain; charset=utf-8",
})
print(r.oheaders.content_type)
print(r.oheaders.content_type.charset)
```

See the [kiss-headers documentation](https://jawah.github.io/kiss-headers/) for other field types.

## Link headers

An API can use a `Link` header to tell you where to find the next page of results.

Niquests parses these headers into `response.links`. Here we also ask HTTPBingo to expose the `Link` header to browser clients so the same example works in Pyodide.

=== "Sync"

    ```{.python .play}
    import niquests

    response = niquests.get('https://httpbingo.org/response-headers', params={
        'Link': '<https://example.test/page/2>; rel="next"',
        'Access-Control-Expose-Headers': 'Link',
    })
    print(response.links['next']['url'])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests


    async def main():
        response = await niquests.aget('https://httpbingo.org/response-headers', params={
            'Link': '<https://example.test/page/2>; rel="next"',
            'Access-Control-Expose-Headers': 'Link',
        })
        print(response.links['next']['url'])


    asyncio.run(main())
    ```

## Header ordering

Niquests preserves the insertion order of the headers you supply. Headers that already exist in the session keep their original positions. To control the order of the defaults too, set `Session.headers` to your own `OrderedDict`.

## Next steps

- [Paginate a REST API](../cookbook/pagination.md)
- [Manage session cookies](cookies.md)
- [Inspect a prepared request](prepared.md)
- [Request and response API](../api/models.md)
