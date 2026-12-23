# Upload a CSV report with a progress bar { #track-an-upload }

Generate a report for 1,000 sample orders and upload it to HTTPBingo. The CSV stays in memory. Use only public sample data with this echo service.

```sh
pip install niquests tqdm
```

=== "Sync"

    ```{.python .record-upload}
    from io import BytesIO
    from niquests import Session
    from tqdm import tqdm

    csv = "order,total\n" + "".join(f"{i},25\n" for i in range(1000))
    report = csv.encode()

    with tqdm(total=len(report), unit="B", unit_scale=True) as bar:
        def update(request):
            bar.update(request.upload_progress.total - bar.n)

        with Session(timeout=15) as session:
            response = session.post(
                "https://httpbingo.org/post",
                data=BytesIO(report),
                headers={"Content-Type": "text/csv"},
                hooks={"on_upload": [update]},
            )
            response.raise_for_status()

    print("HTTP", response.status_code, "for 1000 orders")
    ```

=== "Async"

    ```{.python .record-upload_async}
    import asyncio
    from io import BytesIO
    from niquests import AsyncSession
    from tqdm import tqdm


    async def main():
        csv = "order,total\n" + "".join(f"{i},25\n" for i in range(1000))
        report = csv.encode()

        with tqdm(total=len(report), unit="B", unit_scale=True) as bar:
            async def update(request):
                bar.update(request.upload_progress.total - bar.n)

            async with AsyncSession(timeout=15) as session:
                response = await session.post(
                    "https://httpbingo.org/post",
                    data=BytesIO(report),
                    headers={"Content-Type": "text/csv"},
                    hooks={"on_upload": [update]},
                )
                response.raise_for_status()

        print("HTTP", response.status_code, "for 1000 orders")


    asyncio.run(main())
    ```

## How much has been sent?

You should see a completed progress bar and `HTTP 200 for 1000 orders`. The hook receives a cumulative byte count. Subtract the current progress to advance the bar only by the new bytes.

For an existing file, open it in binary mode and pass the file object as `data`. Change the destination before sending private data. Check the HTTP status separately because a completed upload can still be rejected.

[Upload hooks](../guide/uploads.md) · [Submit a multipart form](form.md)
