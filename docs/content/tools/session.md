---
template: tools.html
tool: session
hide: [toc]
---

# Build a session

Choose **Sync** or **Async**, then change the settings you need. The Python example updates as you go and leaves out options that still use their defaults.

<div id="interactive"></div>

## Run the script

Download `session.py` and run it locally with [Niquests installed](../user/install.md). The script prints the response status and the negotiated HTTP and TLS versions.

```sh
python session.py
```

Use **Copy configuration link** to share your settings. Custom resolver URLs stay in this tab, so sharing is off when you choose them.

## HTTP versions and multiplexing

Leave all versions enabled to let Niquests negotiate. To try [HTTP/3](../guide/http3.md) alone, turn off HTTP/1.1 and HTTP/2. Both ends need QUIC support and the network must allow UDP.

Select **Enable lazy response resolution** to use [multiplexing](../guide/multiplexing.md). The script sends two requests to the same origin and calls `gather()` before reading either result. On HTTP/1.1, each request waits for its own response.

## DNS and IP addresses

**Session default** honors `NIQUESTS_DNS_URL` when set. **System** explicitly uses the operating system resolver. **Split DNS** routes `example.org` and its direct subdomains to the system resolver and other names to Google over HTTPS. Replace the example hosts with your own [resolver rules](../guide/dns.md#route-lookups-by-hostname).

Select one [IP family](../guide/interfaces.md) to restrict connections to IPv4 or IPv6. [Happy Eyeballs](../guide/happy-eyeballs.md) races candidate addresses and can also help when several addresses belong to the same family.

## TLS and certificates

### Choose a backend

**Auto** keeps your environment’s default. Select OpenSSL (`ssl`), Rustls (`rtls`) or BoringSSL (`utls`) to choose a [TLS backend](../guide/backends.md) for TCP connections. HTTP/3 uses qh3 with Rustls for certificate verification. Limiting TLS to 1.2 rules out HTTP/3.

### Trust and revocation

Niquests verifies server certificates by default. For a private CA, choose **Custom PEM bundle** and replace `/path/to/ca.pem` in the script with the path to your bundle.

- **Disable certification validation** sets `verify=False`. Niquests skips [certificate and hostname verification](../guide/certificates.md) and revocation checks. Use this only for local testing.
- **Disable revocation checks** sets `revocation_configuration=None`. Niquests still verifies the certificate chain and hostname but skips [OCSP and CRL checks](../guide/revocation.md).

### Encrypted Client Hello

Choose Rustls or BoringSSL and enable **Encrypted Hello (ECH)**. The script uses your selected HTTPS resolver or Cloudflare DNS over HTTPS to look up [ECH settings](../guide/ech.md) for `encryptedsni.com`. It stops before following redirects so you can check `tls_ech_accepted` on the first connection.

## Timeouts and retries

Set [connect and read timeouts](../guide/errors.md#timeouts) separately to limit connection setup and the wait between reads. The retry count sets the number of extra attempts. For status-based retries, see [retrying rate-limited requests](../cookbook/retries.md).

## Pools and keep-alive { #retries-pools-and-keep-alive }

**Origin pools** controls how many pools Niquests caches. **Connections per pool** sets the size of each [connection pool](../guide/pooling.md).

Under **Configure Keep-alive strategy**, both values are in seconds.

- **Auto close connection after** sets the maximum connection age (`keepalive_delay`). The pool replaces an expired connection when it next checks for reuse. Active requests can finish.
- **Send a ping after** sets how long an HTTP/2 or HTTP/3 connection must be idle (`keepalive_idle_window`) before Niquests sends a [keep-alive ping](../user/advanced.md#keep-alive).

[Inspect connection timings](../guide/timings.md) · [Session parameters](../api/sessions.md#niquests.Session) · [AsyncSession parameters](../api/sessions.md#niquests.AsyncSession)
