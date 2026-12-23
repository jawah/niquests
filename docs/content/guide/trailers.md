# Trailers and early responses

## HTTP trailers

*Added in 3.8.*

Trailers are fields the server sends after the response body. A server can use them to report information it only knows once it has sent the last byte, such as a checksum. The following request asks HTTPBingo to send a trailer named `foo`.

=== "Sync"

    ```{.python .record-trailers}
    import niquests

    response = niquests.get('https://httpbingo.org/trailers?foo=baz')
    print(response.trailers)  # {'foo': 'baz'}
    ```

=== "Async"

    ```{.python .record-trailers_async}
    import asyncio
    import niquests


    async def main():
        async with niquests.AsyncSession() as session:
            response = await session.get(
                'https://httpbingo.org/trailers?foo=baz', stream=True
            )
            await response.content
            print(response.trailers)  # {'foo': 'baz'}


    asyncio.run(main())
    ```

!!! warning

    `trailers` is populated only after the body has
    been consumed completely. Before then, it is an empty
    `CaseInsensitiveDict`.

## Early responses

A server may send one or more informational responses before its final response. A
common example is [103 Early Hints](https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/103). Observe them with the
`early_response` hook.

=== "Sync"

    ```{.python .record-early-hints}
    import niquests

    def early_response_hook(response, **kwargs):
        print(response.status_code, response.headers.get("Link"))

    with niquests.Session() as session:
        response = session.get(
            "https://early-hints.fastlylabs.com/",
            hooks={"early_response": [early_response_hook]},
        )
        print("Final status", response.status_code)
    ```

=== "Async"

    ```{.python .record-early-hints_async}
    import asyncio
    import niquests


    async def main():
        async def early_response_hook(response, **kwargs):
            print(response.status_code, response.headers.get("Link"))

        async with niquests.AsyncSession() as session:
            response = await session.get(
                "https://early-hints.fastlylabs.com/",
                hooks={"early_response": [early_response_hook]},
            )
            print("Final status", response.status_code)


    asyncio.run(main())
    ```

Niquests supports informational responses over HTTP/1.1, HTTP/2, and HTTP/3, although
individual servers may expose them only on selected protocols.

## Next steps

- [Stream a download](streaming.md)
- [Trace requests with hooks](hooks.md)
- [Request and response API](../api/models.md)
