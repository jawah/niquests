# Switch TLS backends

[Choose a TLS backend in the session builder](../tools/session.md?section=tls).

A session can choose its own TLS implementation. The `ssl` backend uses Python’s standard library. The `rtls` and `utls` extras provide Rustls and BoringSSL. The [Chrome profile in `utls`](fingerprints.md) includes both a browser-like TLS handshake and default HTTP headers.

<div class="guide-diagram" data-chart="tls" markdown="1">

**Choose a backend for TLS over TCP**

- **OpenSSL** Select Python’s standard `ssl` module. This option needs no extra package.
- **Rustls** Install `niquests[rtls]` and choose `rtls` for this session.
- **BoringSSL** Install `niquests[utls]` and choose `utls` for this session.

</div>

## Run two TLS backends concurrently

Use separate sessions so each engine has its own connections. These options require a native Python installation with urllib3-future 2.22.900 or later. A browser controls TLS itself.

```sh
python -m pip install "niquests[rtls,utls]" "urllib3-future>=2.22.900,<3"
```

```{.python .record-engines}
import asyncio
from niquests import AsyncSession
from niquests import TLSConfiguration


async def fetch(name):
    tls = TLSConfiguration(backend=name)
    async with AsyncSession(
        tls_configuration=tls
    ) as client:
        url = "https://httpbingo.org/get"
        r = await client.get(url)
        info = r.conn_info
        print(name, info.http_version.value)


async def main():
    await asyncio.gather(
        fetch("rtls"), fetch("utls")
    )


asyncio.run(main())
```

Both requests run concurrently. Check the HTTP version printed for each session. The selected backend handles TLS over TCP. If the server negotiates HTTP/3, qh3 handles QUIC and uses Rustls for certificate verification.

## TLS configuration

*Added in 3.20.0.*

For finer control over TLS, pass a `TLSConfiguration` to a session or
top-level request. It can select a TLS backend, constrain protocol versions, configure
ciphers, and control hostname assertions.

=== "Sync"

    ```{.python .record-configure-rustls}
    import niquests
    from niquests.packages.urllib3.contrib.anytls import ssl

    tls_config = niquests.TLSConfiguration(
        backend="rtls",  # "ssl", "utls", or "rtls"
        min_version=ssl.TLSVersion.TLSv1_2,
        max_version=ssl.TLSVersion.TLSv1_3,
        ciphers=None,
        assert_hostname=None,  # Verify the request hostname normally.
    )

    with niquests.Session(tls_configuration=tls_config) as session:
        response = session.get("https://httpbingo.org/get")

        print(response.conn_info.tls_version.name)

    response = niquests.get(
        "https://httpbingo.org/get",
        tls_configuration=tls_config,
    )
    print(response.status_code)
    ```

=== "Async"

    ```{.python .record-configure-rustls_async}
    import asyncio
    import niquests
    from niquests.packages.urllib3.contrib.anytls import ssl


    async def main():
        tls_config = niquests.TLSConfiguration(
            backend="rtls",
            min_version=ssl.TLSVersion.TLSv1_2,
            max_version=ssl.TLSVersion.TLSv1_3,
            assert_hostname=None,
        )

        async with niquests.AsyncSession(tls_configuration=tls_config) as session:
            response = await session.get("https://httpbingo.org/get")

            print(response.conn_info.tls_version.name)

        response = await niquests.aget(
            "https://httpbingo.org/get",
            tls_configuration=tls_config,
        )
        print(response.status_code)


    asyncio.run(main())
    ```

Every field is optional. Leave `assert_hostname=None` to verify the request hostname. Setting it to `False` allows a valid certificate for a different host. Keep hostname checks enabled in production.

!!! note

    Selecting `backend` requires urllib3-future 2.22.900 or later. Older versions warn and ignore that setting. Other options still apply.

## Alternative TLS backend

*Added in 3.18.3.*

Install Rustls with the `rtls` extra.

```sh
pip install "niquests[rtls]"
```

!!! note

    Run `python -m niquests.help` to check which backend Niquests selected.

The [rtls package](https://github.com/jawah/rtls) exposes a Python `ssl`-compatible interface backed by Rustls and aws-lc-rs. Report backend-specific issues in that project’s issue tracker.

*Added in 3.20.0.*

Select the backend explicitly.

=== "Sync"

    ```{.python .record-backends}
    from niquests import Session
    from niquests import TLSConfiguration

    # Install niquests[rtls] for Rustls.
    url = "https://httpbingo.org/get"
    tls = TLSConfiguration(backend="rtls")
    with Session(tls_configuration=tls) as s:
        response = s.get(url)
        response.raise_for_status()
        info = response.conn_info
        print(info.http_version.value)
        print("Status", response.status_code)
    ```

=== "Async"

    ```{.python .record-backends_async}
    import asyncio
    from niquests import AsyncSession, TLSConfiguration


    async def main():
        url = "https://httpbingo.org/get"
        tls = TLSConfiguration(backend="rtls")
        async with AsyncSession(tls_configuration=tls) as session:
            response = await session.get(url)
            response.raise_for_status()
            info = response.conn_info
            print(info.http_version.value)
            print("Status", response.status_code)


    asyncio.run(main())
    ```


## Next steps

- [Explore TLS impersonation](fingerprints.md)
- [Check ECH negotiation](ech.md)
- [Configure TLS in the session builder](../tools/session.md?section=tls)
- [Configuration API](../api/configuration.md)
