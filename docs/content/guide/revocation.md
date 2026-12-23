# OCSP and CRL

## OCSP and certificate revocation

A certificate can have a valid chain and validity period but still be revoked.
For verified HTTPS, Niquests can ask an Online Certificate Status Protocol (OCSP)
responder about one certificate or look up its serial number in a certificate
revocation list (CRL).

Niquests rejects a certificate it finds revoked. By default, a request can still
succeed if the responder is unavailable. This is called **soft fail**.

Both checks use [`qh3`](../user/install.md). Run `python -m niquests.help` and look
for `ocsp.enabled` in the output. If support is missing on native Python, install
`niquests[ocsp]`. In Pyodide the browser manages TLS.

## Revocation configuration

*Added in 3.16.0.*

Pass a [`RevocationConfiguration`](../api/configuration.md#niquests.RevocationConfiguration)
to either session class. This example prefers CRL and enables strict mode.

=== "Sync"

    ```{.python .record-revocation}
    from niquests import RevocationConfiguration, RevocationStrategy, Session

    configuration = RevocationConfiguration(
        strategy=RevocationStrategy.PREFER_CRL,
        strict_mode=True,
    )
    with Session(revocation_configuration=configuration) as session:
        response = session.get("https://one.one.one.one")
        print(response.status_code)
    ```

=== "Async"

    ```{.python .record-revocation_async}
    import asyncio
    from niquests import AsyncSession, RevocationConfiguration, RevocationStrategy


    async def main():
        configuration = RevocationConfiguration(
            strategy=RevocationStrategy.PREFER_CRL,
            strict_mode=True,
        )
        async with AsyncSession(revocation_configuration=configuration) as session:
            response = await session.get("https://one.one.one.one")
            print(response.status_code)


    asyncio.run(main())
    ```

!!! warning

    Passing `revocation_configuration=None` disables revocation checks.
    This removes a security layer and should be limited to environments with an explicit
    alternative revocation policy.

## Choose a strategy

When the certificate advertises both an OCSP responder and a CRL distribution
point, the strategy determines which checks Niquests attempts.

| Strategy | Checks |
| --- | --- |
| `RevocationStrategy.PREFER_OCSP` (default) | OCSP only |
| `RevocationStrategy.PREFER_CRL` | CRL only |
| `RevocationStrategy.CHECK_ALL` | Both, which can add network requests on cache misses |

If the certificate advertises just one supported endpoint, all three strategies
use it. Niquests 3.21.x recognizes `http://` endpoints. For example, a certificate
with only a CRL distribution point uses CRL even with the default strategy.
If both endpoints are present and the OCSP responder times out, the default
strategy does **not** retry via CRL.

## Strict mode and results

With `strict_mode=True`, Niquests rejects an OCSP `UNKNOWN` result. An unreachable
responder can still produce a `SecurityWarning` and allow the request to proceed.
Set `NIQUESTS_STRICT_OCSP=1` to enable strict mode for both mechanisms across the process.

Despite its name, `response.ocsp_verified` reports a shared result for OCSP and CRL.
For example, a successful CRL check can set it to `True` even if OCSP failed under
`CHECK_ALL`. A value of `None` means no result was recorded. In soft-fail mode,
an OCSP `UNKNOWN` result can set it to `False`.

Niquests caches results in memory and can pause non-strict checks after repeated
responder failures. A successful HTTP response alone gives no assurance that
either check ran.

## Next steps

- [Verify a server certificate](certificates.md)
- [Present a client certificate](mtls.md)
- [Configuration API](../api/configuration.md)
