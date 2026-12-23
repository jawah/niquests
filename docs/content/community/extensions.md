---
hide: [toc]
---

# Extensions { #niquests-extension-ecosystem }

Find a community package for caching, testing or tracing. If you’re migrating from Requests, check how much of your existing setup you can keep.

To build your own extension, [write a DNS resolver](../guide/custom-resolvers.md),
[customize HTTP requests](../guide/adapters.md#extend-an-http-adapter) or
[implement a new URL scheme](../guide/adapters.md#implement-a-new-url-scheme).

<div id="extension-catalog" markdown="1">

<section markdown="1">

## Built for Niquests { #native-niquests-extensions }

- [**Response caching** Reuse responses in memory, on disk or in SQLite. `niquests-cache`](../extensions/cache.md){ data-icon="database" }
- [**HTTP testing** Match requests and return test responses with pytest. `niquests-mock`](../extensions/testing.md){ data-icon="flask-conical" }
- [**OpenTelemetry** Trace requests and measure connection timings. `opentelemetry-instrumentation-niquests`](../extensions/tracing.md){ data-icon="activity" }
- [**Paymos payments** Authenticate Paymos Merchant API v1 requests, run HTTP/2 multiplexed sessions, and verify HMAC-SHA256 webhooks. `niquests-paymos`](https://pypi.org/project/niquests-paymos/){ data-icon="shield-check" }

</section>

<section markdown="1">

## Requests compatibility { #extensions-from-requests-to-niquests }

Choose a package for setup notes and examples. These ratings describe the documented integration paths. Check the versions you use before migrating.

| Package | Use | Compatibility |
| --- | --- | --- |
| [requests-cache](../extensions/requests.md#requests-cache) | Reuse HTTP responses across runs | Small change |
| [responses](../extensions/requests.md#responses) | Stub HTTP calls in tests | Patch required |
| [betamax](../extensions/requests.md#betamax) | Record and replay HTTP tests | Patch required |
| [requests-toolbelt](../extensions/requests.md#requests-toolbelt) | Build multipart bodies and use Requests utilities | Patch required |
| [requests-aws4auth](../extensions/requests.md#requests-aws4auth) | Sign requests with AWS Signature Version 4 | Direct |
| [requests-file](../extensions/requests.md#requests-file) | Read local files through a file adapter | Patch required |
| [requests-mock](../extensions/requests.md#requests-mock) | Register mock routes in pytest | Patch required |
| [requests-ntlm](../extensions/requests.md#requests-ntlm) | Authenticate with NTLM | Direct |
| [requests-unixsocket](../extensions/requests.md#requests-unixsocket) | Reach a service over a Unix socket | Patch required |
| [requests-futures](../extensions/requests.md#requests-futures) | Schedule requests with futures | Unsupported |
| [requests-kerberos](../extensions/requests.md#requests-kerberos) | Authenticate with Kerberos | Direct |
| [requests-pkcs12](../extensions/requests.md#requests-pkcs12) | Load a client certificate from a PKCS#12 bundle | Direct |
| [requests-ntlm3](../extensions/requests.md#requests-ntlm3) | Authenticate with NTLM using requests-ntlm3 | Direct |
| [requests-gssapi](../extensions/requests.md#requests-gssapi) | Negotiate authentication via GSSAPI | Direct |
| [requests-oauthlib](../extensions/requests.md#requests-oauthlib) | Use OAuth 1 or OAuth 2 sessions | Small change |
| [vcrpy](../extensions/requests.md#vcrpy) | Record and replay cassettes for sync tests | Direct |

</section>

</div>

Each extension has its own maintainers. Use the project links in the guides to report issues or check supported versions.
