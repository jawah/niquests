# TLS impersonation { #tls-fingerprints-and-ech }

The optional [`utls` backend](https://pypi.org/project/utls/) uses BoringSSL to
imitate how Google Chrome connects to a website. To verify a server certificate
by its digest, see [certificate pinning](pinning.md).

## What Chrome profile does Niquests use?

Chrome is the only browser `utls` currently supports. Its default profile,
`chrome:stable`, is the latest stable Chrome profile bundled with your
installed version of `utls`. The version of Chrome on your computer has no effect.

The profile covers both the TLS handshake and the **default HTTP headers**
Chrome sends when opening a page. When the profile is active, the transport
adds headers such as `User-Agent`, `Accept-Language` and `Sec-CH-UA`.
Headers already set on the session or request take precedence. Check what
your server receives, since `session.headers` only shows the session defaults.

## TLS fingerprints such as JA3 and JA4

*Added in 3.19.0.*

JA3 and JA4 describe characteristics of the TLS ClientHello. Changing the
`User-Agent` header alone has no effect on that handshake.

Install the `utls` extra.

```sh
pip install "niquests[utls]"
```

Check the default TLS backend. Look for **BoringSSL** in the output.

```sh
python -m niquests.help
```

!!! warning

    A TLS fingerprint does not bypass authorization, rate limits, access
    policies, or IP-based blocking. Respect the service's terms and limits.

## Select BoringSSL for one session

*Added in 3.20.0.*

Select `utls` explicitly with `tls_configuration`. These examples disable
HTTP/3 so the connection uses BoringSSL over TCP.

=== "Sync"

    ```{.python .record-fingerprints}
    from niquests import Session, TLSConfiguration

    # Use BoringSSL over TCP for this session.
    tls = TLSConfiguration(backend="utls")
    with Session(tls_configuration=tls, disable_http3=True) as session:
        print("Connecting with BoringSSL")
        response = session.get("https://httpbingo.org/get")
        print("Protocol", response.conn_info.http_version.value)
        print("Status", response.status_code)
    ```

=== "Async"

    ```{.python .record-fingerprints_async}
    import asyncio
    from niquests import AsyncSession, TLSConfiguration


    async def main():
        tls = TLSConfiguration(backend="utls")
        async with AsyncSession(tls_configuration=tls, disable_http3=True) as session:
            response = await session.get("https://httpbingo.org/get")
            print("Protocol", response.conn_info.http_version.value)
            print("Status", response.status_code)


    asyncio.run(main())
    ```

## Next steps

- [Switch TLS backends](backends.md)
- [Check ECH negotiation](ech.md)
- [Configure TLS in the session builder](../tools/session.md?section=tls)
- [Configuration API](../api/configuration.md)
