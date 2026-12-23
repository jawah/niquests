# Proxies { #proxies-and-unix-sockets }

## Configure a proxy { #proxies }

Pass `proxies` to configure one request. Replace `proxy.example:3128` with your proxy’s address. The dictionary key refers to the destination scheme. An HTTP proxy can also handle HTTPS destinations.

=== "Sync"

    ```{.python .download .local-setup}
    import niquests

    proxies = {
        'http': 'http://proxy.example:3128',
        'https': 'http://proxy.example:3128',
    }
    r = niquests.get('http://example.org', proxies=proxies)
    print(r.status_code)
    ```

=== "Async"

    ```{.python .download .local-setup}
    import asyncio
    import niquests


    async def main():
        proxies = {
            'http': 'http://proxy.example:3128',
            'https': 'http://proxy.example:3128',
        }
        r = await niquests.aget('http://example.org', proxies=proxies)
        print(r.status_code)


    asyncio.run(main())
    ```

To set the proxy once for the whole session, pass `proxies=` to the constructor.

```{.python .download .local-setup}
import niquests

proxies = {
    "http": "http://proxy.example:3128",
    "https": "http://proxy.example:3128",
}
with niquests.Session(proxies=proxies) as session:
    r = session.get("https://example.org")
    print(r.status_code)
```

!!! warning

    Environment proxies can take precedence over `session.proxies`. To choose a proxy for a particular request, pass `proxies=` directly to that request.

!!! note

    This section also applies to WebSockets. By default, `wss://` uses the
    `https` proxy and `ws://` uses the `http` proxy. Add a `wss` or `ws` key
    to route either scheme differently.

### Environment variables

Niquests reads `http_proxy`, `https_proxy`, `no_proxy` and `all_proxy` from the environment by default. Uppercase variants are also supported. Use `NO_PROXY` to bypass the proxy for local hosts.

```sh
export HTTP_PROXY="http://proxy.example:3128"
export HTTPS_PROXY="http://proxy.example:3128"
export NO_PROXY="localhost,127.0.0.1,::1"
```

For Basic authentication, the proxy URL takes the form `http://user:password@proxy.example:3128`. Keep credentials out of version control and shell history.

To give a proxy for a specific scheme and host, use the
`scheme://hostname` form for the key.  This will match for
any request to the given scheme and exact hostname.

```{.python .snippet}
proxies = {'http://10.20.1.128': 'http://10.10.1.10:5323'}
```

Note that proxy URLs must include the scheme.

A proxy that tunnels HTTPS can pass the TLS connection through unchanged. If your organization inspects HTTPS traffic and reissues certificates, you may need its CA in your trust store. This example counts the roots supplied by `wassima`.

```{.python .record-ca-bundle}
from wassima import generate_ca_bundle

bundle = generate_ca_bundle()
print("Trusted roots", bundle.count("-----BEGIN CERTIFICATE-----"))
```

To supply a different CA bundle, set `REQUESTS_CA_BUNDLE` or its fallback, `CURL_CA_BUNDLE`.

```sh
export REQUESTS_CA_BUNDLE="/path/to/ca-bundle.pem"
```

### SOCKS

*Added in 2.10.0.*

Install the `socks` extra for SOCKS proxy support.

```sh
python -m pip install "niquests[socks]"
```

Use a SOCKS URL for each destination scheme.

```{.python .snippet}
proxies = {
    'http': 'socks5://proxy.example:1080',
    'https': 'socks5://proxy.example:1080'
}
```

Choose `socks5` to resolve hostnames on the client or `socks5h` to let the proxy resolve them.

## Next steps

- [Connect to a Unix socket](unix-sockets.md)
- [Verify a server certificate](certificates.md)
- [Session API](../api/sessions.md)
