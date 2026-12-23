# Build a reusable GitHub API client

Compare two repositories without repeating the API URL, headers or timeout. Both calls below use GitHub’s public API and work without a token.

=== "Sync"

    ```{.python .play}
    from niquests import Session

    headers = {"Accept": "application/vnd.github+json"}
    with Session(base_url="https://api.github.com", headers=headers, timeout=15) as github:
        for repo in ["jawah/niquests", "jawah/urllib3.future"]:
            response = github.get(f"/repos/{repo}")
            response.raise_for_status()
            project = response.json()
            print(project["full_name"], project["stargazers_count"], "stars")
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    from niquests import AsyncSession


    async def main():
        headers = {"Accept": "application/vnd.github+json"}
        async with AsyncSession(base_url="https://api.github.com", headers=headers, timeout=15) as github:
            for repo in ["jawah/niquests", "jawah/urllib3.future"]:
                response = await github.get(f"/repos/{repo}")
                response.raise_for_status()
                project = response.json()
                print(project["full_name"], project["stargazers_count"], "stars")


    asyncio.run(main())
    ```

## Use it in your project

Change the repository names to compare your own projects. You’ll get one line per repository with its current star count.

For private repositories, run locally and add an `Authorization` header with a bearer token from your application’s configuration. Keep authenticated sessions dedicated to their service. A session with a base URL still accepts absolute URLs.

[Session defaults](../user/advanced.md) · [Authentication](../user/authentication.md) · [List releases](pagination.md)
