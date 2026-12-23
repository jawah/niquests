# Mutual TLS

Replace the example paths and host with your own before running these examples. Use a client certificate when the server asks your application to prove its identity. The `cert` parameter supplies the client identity. The `verify` parameter controls how Niquests checks the server.

## Client certificates

You can also specify a local certificate to use as a client certificate, as a single
file (containing the private key and the certificate) or as a tuple of both
files' paths:

```{.python .download .local-setup}
import niquests

response = niquests.get(
    'https://service.example',
    cert=('/path/client.cert', '/path/client.key'),
)
```

For a combined PEM file, use `with niquests.Session(cert="/path/client.pem") as session:` to send the same identity on subsequent requests.

Niquests raises `OSError` if the certificate or key path does not exist. An invalid PEM file can cause an `SSLError` during TLS setup.

!!! warning

    The private key must be unencrypted unless you supply its passphrase.

You may specify the private key passphrase using the following example:

```{.python .download .local-setup}
import niquests

response = niquests.get(
    'https://service.example',
    cert=('/path/client.cert', '/path/client.key', 'my_key_password'),
)
```

### DNS with mTLS

You can pass a client certificate to authenticate to a DNS resolver:

```{.python .snippet}
from niquests.packages.urllib3 import ResolverDescription
from niquests import Session

rd = ResolverDescription.from_url("doq://my-resolver.tld")
rd["cert_data"] = certificate_pem
rd["key_data"] = private_key_pem
rd["key_password"] = ...

with Session(resolver=rd) as s:
    ...
```

!!! note

    Instead of in-memory PEM content, use `cert_file` and `key_file` for paths.

This method of authentication is broadly used with DNS over TLS, QUIC, and HTTPS.

## In-memory certificates

Both `verify` and `cert` accept PEM content in memory. For `verify`, pass a
`str` or `bytes` containing one or more CA certificates. For mTLS, pass either a
single `str` containing the client certificate and private key, a
`(certificate_pem, private_key_pem)` tuple, or a
`(certificate_pem, private_key_pem, password)` tuple. A plain string without a PEM
certificate marker is interpreted as a file path.

## Next steps

- [Verify a server certificate](certificates.md)
- [Check certificate revocation](revocation.md)
- [Session API](../api/sessions.md)
