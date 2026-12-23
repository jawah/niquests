# Submit a form with a file attachment

Send the name of a project and a small CSV report in a single request. HTTPBingo echoes the fields and the file so you can check what arrived. Only send sample data to this public service.

=== "Sync"

    ```{.python .play}
    from niquests import Session

    report = b"item,total\norders,42\nreturns,2\n"
    files = {"report": ("totals.csv", report, "text/csv")}

    with Session(timeout=10) as session:
        response = session.post(
            "https://httpbingo.org/post",
            data={"project": "niquests"},
            files=files,
        )
        response.raise_for_status()
        receipt = response.json()
        print(receipt["form"]["project"][0])
        print(receipt["files"]["report"][0])
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    from niquests import AsyncSession


    async def main():
        report = b"item,total\norders,42\nreturns,2\n"
        files = {"report": ("totals.csv", report, "text/csv")}

        async with AsyncSession(timeout=10) as session:
            response = await session.post(
                "https://httpbingo.org/post",
                data={"project": "niquests"},
                files=files,
            )
            response.raise_for_status()
            receipt = response.json()
            print(receipt["form"]["project"][0])
            print(receipt["files"]["report"][0])


    asyncio.run(main())
    ```

## Check the result

You should see `niquests` followed by the CSV rows. The key `report` is the form field name. The tuple sets the uploaded filename, contents and media type. Niquests adds the multipart boundary for you.

[Send files](../guide/uploads.md) · [Track an upload](upload.md)
