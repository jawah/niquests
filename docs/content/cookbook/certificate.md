# Check when an HTTPS certificate expires

Find the certificate presented for a request and print its expiration date. Use the same session and TLS settings as the application you’re checking.

=== "Sync"

    ```{.python .record-certificate}
    from niquests import Session

    url = "https://www.cloudflare.com/robots.txt"
    with Session(timeout=15) as session:
        response = session.get(url)
        response.raise_for_status()
        certificate = response.conn_info.certificate_dict
        if certificate:
            print(response.url)
            print("Subject", certificate["subject"])
            print("Expires", certificate["notAfter"])
        else:
            print("No certificate details available")
    ```

=== "Async"

    ```{.python .record-certificate_async}
    import asyncio
    from niquests import AsyncSession


    async def main():
        url = "https://www.cloudflare.com/robots.txt"
        async with AsyncSession(timeout=15) as session:
            response = await session.get(url)
            response.raise_for_status()
            certificate = response.conn_info.certificate_dict
            if certificate:
                print(response.url)
                print("Subject", certificate["subject"])
                print("Expires", certificate["notAfter"])
            else:
                print("No certificate details available")


    asyncio.run(main())
    ```

## What to look for

The subject identifies the certificate and `notAfter` is its expiration time. The exact values change when the site renews its certificate. If the request follows redirects, the final URL and certificate may belong to a different host.

[Certificate verification](../guide/certificates.md) · [Network timings](../guide/timings.md)
