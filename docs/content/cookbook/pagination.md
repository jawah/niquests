# List every release of a GitHub repository

Build a release history for Niquests. GitHub returns results in pages. Follow its `next` link until there are no more pages.

=== "Sync"

    ```{.python .play}
    from niquests import Session

    url = "https://api.github.com/repos/jawah/niquests/releases?per_page=50"
    tags = []

    with Session(headers={"Accept": "application/json"}, timeout=15) as github:
        while url:
            response = github.get(url)
            response.raise_for_status()
            tags.extend(release["tag_name"] for release in response.json())
            url = response.links.get("next", {}).get("url")

    print(len(tags), "releases")
    print("First five:", *tags[:5])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    from niquests import AsyncSession


    async def main():
        url = "https://api.github.com/repos/jawah/niquests/releases?per_page=50"
        tags = []

        async with AsyncSession(headers={"Accept": "application/json"}, timeout=15) as github:
            while url:
                response = await github.get(url)
                response.raise_for_status()
                tags.extend(release["tag_name"] for release in response.json())
                url = response.links.get("next", {}).get("url")

        print(len(tags), "releases")
        print("First five:", *tags[:5])


    asyncio.run(main())
    ```

## Check the result

The script prints the total number of releases and the first five tags. Try `per_page=100`. The total should stay the same if no releases have changed.

`response.links` parses the HTTP `Link` header. The next URL already includes the page number. On the final page, the lookup returns `None`. If GitHub returns `403` or `429`, check the public API rate limit before trying again.

[Read Link headers](../guide/headers.md#link-headers) · [Handle rate limits](retries.md)
