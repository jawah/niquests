# Encrypted Client Hello { #ech }

Use ECH to protect the server name in the TLS handshake. Check `tls_ech_accepted` to see whether the server accepted ECH for a particular connection.

## Check a connection { #encrypted-client-hello }

*Added in 3.18.3.*

Encrypted Client Hello (ECH) requires HTTPS DNS records containing the server's ECH
configuration. The result describes this connection. `False` means the connection did not use ECH and `unknown` means the transport supplied no result.

=== "Sync"

    ```{.python .record-ech}
    import niquests

    with niquests.Session(
        resolver="doh+cloudflare://",
        tls_configuration=niquests.TLSConfiguration(backend="rtls"),
    ) as session:
        response = session.get("https://encryptedsni.com", allow_redirects=False)
        accepted = getattr(response.conn_info, "tls_ech_accepted", None)
        print("ECH accepted", accepted if accepted is not None else "unknown")
    ```

=== "Async"

    ```{.python .record-ech_async}
    import asyncio
    import niquests


    async def main():
        async with niquests.AsyncSession(
            resolver="doh+cloudflare://",
            tls_configuration=niquests.TLSConfiguration(backend="rtls"),
        ) as session:
            response = await session.get(
                "https://encryptedsni.com", allow_redirects=False
            )
            accepted = getattr(response.conn_info, "tls_ech_accepted", None)
            print("ECH accepted", accepted if accepted is not None else "unknown")


    asyncio.run(main())
    ```

!!! warning

    A custom resolver capable of HTTPS-record queries is required because the
    standard-library system resolver does not expose those records. Without a trusted
    HTTPS record, Niquests cannot obtain the HPKE public key used by ECH.

!!! note

    This example selects Rustls with `niquests[rtls]` and requires urllib3-future 2.22.900 or later for explicit backend selection. Use a TLS backend with
    ECH support. Both Rustls (`rtls`) and BoringSSL (`utls`) support ECH.

## Next steps

- [Choose a DNS resolver](dns.md)
- [Switch TLS backends](backends.md)
- [Configure TLS in the session builder](../tools/session.md?section=tls)
- [Configuration API](../api/configuration.md)
