# Redirects and history

## Inspect a redirect chain { #redirection-and-history }

`get()` follows redirects by default. `head()` leaves them for you to handle unless you pass `allow_redirects=True`. Each intermediate response appears in `history`, oldest first. The final response has its own `url` and `status_code`.

Use the same endpoint to see a redirect before and after following it. A native client exposes the intermediate responses. The browser manages redirects itself.

=== "Sync"

    ```{.python .record-redirects}
    from niquests import Session

    with Session(base_url="https://httpbingo.org") as session:
        first = session.get("/redirect/2", allow_redirects=False)
        print(first.status_code, first.headers["Location"])

        final = session.get("/redirect/2")
        print([step.status_code for step in final.history])
        print(final.status_code, final.url)
    ```

=== "Async"

    ```{.python .record-redirects_async}
    import asyncio
    from niquests import AsyncSession


    async def main():
        async with AsyncSession(base_url="https://httpbingo.org") as session:
            first = await session.get("/redirect/2", allow_redirects=False)
            print(first.status_code, first.headers["Location"])

            final = await session.get("/redirect/2")
            print([step.status_code for step in final.history])
            print(final.status_code, final.url)


    asyncio.run(main())
    ```

`allow_redirects=False` lets you inspect `response.next` before sending the next prepared request. To bound a chain, set `session.max_redirects`. Exceeding it raises `niquests.TooManyRedirects`.

## Next steps

- [Manage session cookies](cookies.md)
- [Handle timeouts and errors](errors.md)
- [Request and response API](../api/models.md)
