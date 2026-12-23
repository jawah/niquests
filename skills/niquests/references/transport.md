# Choose HTTP versions, DNS and TLS in Niquests

## Enable or disable HTTP protocols

Set these keyword arguments on a fresh native `Session` or `AsyncSession`. All three versions are eligible by default. To re-enable an excluded version, omit its flag or pass `False` when constructing the next session. There is no `http2=True` switch.

| Intended behavior | Constructor arguments |
| --- | --- |
| Allow HTTP/1.1, HTTP/2 and HTTP/3 | No flags |
| Allow HTTP/1.1 and HTTP/2 over TCP | `disable_http3=True` |
| Exclude HTTP/2, keep HTTP/1.1 and HTTP/3 eligible | `disable_http2=True` |
| Exclude HTTP/1.1 | `disable_http1=True` |
| HTTP/1.1 only | `disable_http2=True, disable_http3=True` |
| HTTP/2 only | `disable_http1=True, disable_http3=True` |
| HTTP/3 only | `disable_http1=True, disable_http2=True` on an HTTPS origin with QUIC support |

Leave at least one usable version. A constrained client can fail when the peer or network lacks support. Plain `http://` with HTTP/1.1 disabled requires a server that speaks HTTP/2 with prior knowledge (h2c). HTTP/3 requires TLS and UDP. Neither an in-process app nor a browser fetch tests native negotiation.

To check a specific endpoint, disable redirects and inspect `r.http_version` after gathering any deferred result. For example, use `with Session(disable_http3=True) as s` and check `s.get(url, allow_redirects=False).http_version`. Inspect `r.history` separately when following redirects.

## Route DNS inside a session

To apply a policy to the addresses returned by DNS, [extend the resolver](extending.md#filter-dns-answers). Host routing alone only selects a provider.

Use the resolver URL's `hosts` setting for per-host routing. Pass the same list to either client, for example `Session(resolver=["system://default?hosts=www.cloudflare.com", "doh+google://"])`. One session handles both routes, including new lookups after redirects.

- A matching name goes to the restricted resolver. If every matching resolver fails, the unrestricted resolver does not receive that name. Other public names use Google DoH here.
- Use `?hosts=example.org,*.example.org` for the bare domain and one level of subdomains. For a test with a fixed address use `in-memory://default?hosts=service.test:127.0.0.1`.
- For redundancy, use an unrestricted list of permitted resolvers. Concurrent lookups can start with different resolvers. Avoid sending internal names to public fallbacks. Scope all internal zones explicitly and check the matching and nonmatching names. A proxy may perform its own lookups.
- Keep the project's DNS provider unless a change is intended. A resolver URL selects a protocol and provider, for example `doh+cloudflare://`, `dot+google://` or `doq+adguard://`. Encrypted DNS protects the hop to that resolver. The resolver still sees the name. Preserve certificate checks there too.
- If `resolver` is omitted, check `NIQUESTS_DNS_URL`, then the system resolver. For programmatic configuration use `niquests.packages.urllib3.ResolverDescription` with `Session` and `AsyncResolverDescription` with `AsyncSession`.

## HTTP/3 discovery and routing

| Question | Niquests behavior and action |
| --- | --- |
| What protocol did we actually use? | `r.http_version` is normally `11`, `20` or `30`. When available, `r.conn_info.http_version.value` gives a display string. Handle missing metadata. |
| Why HTTP/2 instead of HTTP/3? | Check qh3 availability, an HTTPS origin, service advertisements, proxy behavior and UDP reachability. Discovery can use Alt-Svc, cached information or a resolver supporting HTTPS records. Repeated GETs do not guarantee an upgrade. |
| Known HTTP/3 service? | Before the first call use `s.quic_cache_layer.add_domain("service.example")` to try QUIC while keeping fallback available. `port=` identifies the original HTTPS port, `alt_port=` the QUIC port. |
| Avoid auto-upgrade for one service? | On a fresh default cache call `s.quic_cache_layer.exclude_domain("service.example")` before discovery. Use `disable_http3=True` to exclude it for the entire session. |
| Why does a new connection stall? | Compare lookup and connection timings. For multiple candidate addresses try `happy_eyeballs=True` to race connection attempts. It does not duplicate application requests. |
| Which network path? | Check environment proxies and `NO_PROXY` first. `proxies={"https": "http://proxy.example:8080"}` maps an HTTPS destination to an HTTP proxy. Inspect `niquests[socks]` for SOCKS and `source_address=(local_ip, 0)` for binding. |
| Local Unix service? | On supported systems encode the socket path as the authority, e.g. `http+unix://%2Ftmp%2Fservice.sock/health`. Keep transport-specific schemes separate from ordinary internet URLs. |

`multiplexed=True` changes response scheduling. Check `r.lazy` before resolution and the negotiated version afterwards. For connection setup details inspect `r.conn_info` when available, including `resolution_latency`, `established_latency` and `tls_handshake_latency`. These can be missing on a reused connection.

## TLS per session

Keep these choices independent.

| Choice | Setting |
| --- | --- |
| Server trust | Use the default trust store or `verify=ca_bundle_path` for the intended authority. Keep hostname checks enabled. |
| Client identity | `cert=(cert_path, key_path)` for mTLS or a combined PEM. Keep keys out of logs and examples. |
| Pinned peer certificate | `verify="sha256_" + trusted_digest` is an alternative verification policy. Confirm pin source and rotation requirements before using it. |
| TLS implementation | `TLSConfiguration(backend="ssl")` selects Python SSL. `"rtls"` uses Rustls and `"utls"` uses BoringSSL. Check the matching optional extra. |
| Revocation | Preserve the application's [OCSP and CRL policy](#ocsp-and-crl-revocation-checks). Passing `revocation_configuration=None` disables both checks. |

Explicit backend selection requires Niquests 3.20+ with urllib3-future 2.22.900+. Use independent sessions to run different TLS profiles in one event loop. This Python 3.11+ example compares two requested profiles for a controlled, repeatable GET with both extras installed.

```python
import asyncio
from niquests import AsyncSession, TLSConfiguration


async def compare_profiles(url, verify=True):
    async def fetch(backend):
        tls = TLSConfiguration(backend=backend)
        async with AsyncSession(tls_configuration=tls, verify=verify) as client:
            r = await client.get(url, timeout=(3, 10), allow_redirects=False)
            r.raise_for_status()
            return r.status_code, r.http_version

    async with asyncio.TaskGroup() as group:
        tasks = {key: group.create_task(fetch(key)) for key in ("rtls", "utls")}
    return {key: task.result() for key, task in tasks.items()}
```

Report the requested backend separately from the negotiated protocol. The example returns the HTTP status and version for each session. To compare TLS fingerprints, check what the server observed.

For ECH, pair a trusted resolver capable of HTTPS-record queries with Rustls or BoringSSL. The system resolver alone does not expose these records. Check service support, TLS 1.3 and `getattr(r.conn_info, "tls_ech_accepted", None)`. Report acceptance only for `True`. A missing result means unknown.

To diagnose a verification failure, check the intended hostname, CA path, environment overrides, effective route and nested exception. Keep trust and identity stable for a pool's lifetime. Create separate sessions when changing them, particularly with open streams. Validate the fix against the intended CA and a deliberately unrelated **local test CA**. Keep [certificate and hostname verification](https://docs.python.org/3/library/ssl.html#security-considerations) enabled. Do not retry verification failures with `verify=False`, disable hostname checks, or turn off revocation to make a test pass.

## OCSP and CRL revocation checks

For verified HTTPS, Niquests can query a certificate's status via [OCSP](https://www.rfc-editor.org/rfc/rfc6960.html#section-2.2) or look up its serial number in a [certificate revocation list (CRL)](https://www.rfc-editor.org/rfc/rfc5280.html#section-3.3). Both use `qh3`. On native Python check `ocsp.enabled` in `python -m niquests.help`. If support is missing, install `niquests[ocsp]`. In Pyodide the browser manages TLS.

Keep the session default unless the application specifies a policy. For example, pass `revocation_configuration=niquests.RevocationConfiguration(strategy=niquests.RevocationStrategy.PREFER_CRL, strict_mode=True)` to `Session` or `AsyncSession` for strict checks with a CRL preference. See the [sync and async examples](https://niquests.readthedocs.io/en/latest/guide/revocation/).

| Strategy | When the certificate advertises both supported endpoints |
| --- | --- |
| `PREFER_OCSP` (default) | Query OCSP. |
| `PREFER_CRL` | Use the CRL. |
| `CHECK_ALL` | Attempt both. Allow for extra network requests on cache misses. |

With just one supported endpoint, all three strategies use it. Niquests 3.21.x looks for `http://` endpoints in the certificate. A responder failure does not trigger a switch to the other mechanism.

- Niquests rejects confirmed revocations even in the default soft-fail mode. An OCSP `UNKNOWN` result can leave `response.ocsp_verified` set to `False` and the request successful.
- `strict_mode=True` rejects OCSP `UNKNOWN`. An unreachable responder can still trigger a `SecurityWarning` and allow the request to proceed. `NIQUESTS_STRICT_OCSP=1` enables strict mode process-wide for both mechanisms.
- Both checks write `response.ocsp_verified`. CRL can set it to `True` even if OCSP failed under `CHECK_ALL`. Treat `None` as no result. Use fresh sessions when testing different outcomes because Niquests caches results.
- If policy requires confirmation before sending data, a response flag arrives too late. Verify whether the server receives an HTTP request with a revoked certificate and with an unavailable responder.

## TLS impersonation and browser-like fingerprints

[`utls`](https://pypi.org/project/utls/) supports Chrome only. Its default `chrome:stable` preset tracks the latest stable Chrome profile bundled with the installed package. It supplies both a BoringSSL ClientHello and Chrome's default HTTP headers for page navigation. Existing session and request headers win. Check the headers received by the service. [JA3 and JA4](https://developers.cloudflare.com/bots/additional-configurations/ja3-ja4-fingerprint/) describe the handshake observed by the server.

For a compatibility test against a service you control, install `niquests[utls]` and pass `tls_configuration=TLSConfiguration(backend="utls")` to a fresh `Session` or `AsyncSession` as in the example above. A reused connection skips the handshake. Keep HTTP/3 available for normal traffic. If the test specifically requires BoringSSL over TCP, set `disable_http3=True` on the test session because qh3 handles the QUIC handshake.

Keep certificate and hostname checks enabled. A client fingerprint describes how the client connects. Certificate pinning authenticates the server. See the [TLS impersonation guide](https://niquests.readthedocs.io/en/latest/guide/fingerprints/) for sync and async examples.
