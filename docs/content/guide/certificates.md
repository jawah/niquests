# Certificate verification { #certificates-and-mutual-tls }

## TLS certificate verification

Niquests verifies TLS certificates for HTTPS requests, like a web browser. Verification
is enabled by default, and Niquests raises `SSLError` when
it cannot verify a certificate. A normally configured public endpoint succeeds:

```{.python .record-verify-server}
import niquests

r = niquests.get("https://httpbingo.org/get")
print(r.status_code, r.conn_info.tls_version.name)
```

For a private CA, pass a bundle file or a directory of trusted certificates to `verify=`. Set it on `Session(verify="/path/to/ca.pem")` to use it for all calls, or pass `verify=` to one request.

!!! note

    If `verify` is set to a path to a directory, the directory must have been processed using
    the `c_rehash` utility supplied with OpenSSL.

This list of trusted CAs can also be specified through the `REQUESTS_CA_BUNDLE` environment variable.
If `REQUESTS_CA_BUNDLE` is not set, `CURL_CA_BUNDLE` is used as a fallback.

`verify=False` skips certificate and hostname checks. Reserve it for controlled local tests. For a local server with a private CA, prefer trusting the test CA explicitly.

By default, `verify` is `True`. It controls server certificates, not client certificates.

## CA certificates

Niquests obtains its default CA certificates through [wassima](https://github.com/jawah/wassima). It prefers the
operating system trust store when the platform exposes one. If no system roots
are accessible, wassima falls back to its embedded bundle derived from the
Common CA Database (CCADB), rather than `certifi`.

On Linux and BSD systems, wassima also detects a system trust store that has not
been updated in the last three years. In that case, it augments the stale system
roots with its embedded CCADB bundle so recently added public roots remain
available.

## Use a custom CA without losing the system CAs

If an application needs both public and private roots, it can register an additional CA with `wassima` before its first request. Pass the CA certificate as a PEM string.

```{.python .snippet}
import wassima

wassima.register_ca(my_own_ca_pem_str)
```

!!! warning

    Registration changes the trust policy for the whole process. The added CA can issue certificates for any hostname. Leave that decision to the application. In a reusable library, let callers pass a CA bundle through `verify=`.

For local HTTPS development, Niquests can also use certificates issued by a CA that you have installed in the operating system trust store.

## Next steps

- [Check when a certificate expires](../cookbook/certificate.md)
- [Present a client certificate](mtls.md)
- [Pin a certificate fingerprint](pinning.md)
- [Check certificate revocation](revocation.md)
- [Configuration API](../api/configuration.md)
