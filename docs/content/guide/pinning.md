# Certificate pinning

Use a certificate fingerprint when a service provides a trusted digest of its server certificate. The examples below assume you have the service URL and its expected SHA-256 digest.

## Verify certificate fingerprint

*Added in 3.5.4.*

Certificate fingerprint pinning is an alternative verification policy. Pin rotation is
operationally fragile, so prefer normal CA and hostname verification.

=== "Sync"

    ```{.python .snippet}
    import niquests

    response = niquests.get(url, verify=f"sha256_{expected_sha256}")
    ```

=== "Async"

    ```{.python .snippet}
    import asyncio
    import niquests

    response = asyncio.run(niquests.aget(url, verify=f"sha256_{expected_sha256}"))
    ```

!!! warning

    SHA-256 and SHA-1 are supported, and the `sha256_` or `sha1_` prefix
    is mandatory.

## Next steps

- [Verify a server certificate](certificates.md)
- [Explore TLS impersonation](fingerprints.md)
- [Session API](../api/sessions.md)
