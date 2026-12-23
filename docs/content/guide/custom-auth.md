# Custom authentication { #authentication-handlers }

Use an authentication handler when an API needs a custom header or a per-request signature. For Basic, Digest or bearer credentials, see [Authentication](../user/authentication.md).

## Write a handler { #custom-authentication }

Subclass `AuthBase` or `AsyncAuthBase`. Niquests calls the handler with a prepared request before sending it. Set the header and return the request. This example uses a public test value.

=== "Sync"

    ```{.python .play}
    import niquests
    from niquests.auth import AuthBase

    class TokenAuth(AuthBase):
        def __init__(self, token):
            self.token = token

        def __call__(self, request):
            request.headers['X-Application-Token'] = self.token
            return request

    response = niquests.get(
        'https://httpbingo.org/headers', auth=TokenAuth('example-token')
    )
    print(response.json()["headers"]["X-Application-Token"])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import niquests
    from niquests.auth import AsyncAuthBase


    class TokenAuth(AsyncAuthBase):
        def __init__(self, token):
            self.token = token

        async def __call__(self, request):
            request.headers['X-Application-Token'] = self.token
            return request


    async def main():
        async with niquests.AsyncSession() as session:
            response = await session.get(
                'https://httpbingo.org/headers', auth=TokenAuth('example-token')
            )
        print(response.json()["headers"]["X-Application-Token"])


    asyncio.run(main())
    ```

!!! note

    To send a Bearer token, pass the token string directly as `auth=...`.

## Next steps

- [Choose an authentication method](../user/authentication.md)
- [Trace requests with hooks](hooks.md)
- [Authentication API](../api/auth.md)
