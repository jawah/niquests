---
name: niquests
description: Write, optimize, review or debug Python clients and in-process app tests using Niquests, or migrate Requests, HTTPX or aiohttp code to Niquests. Extend Niquests with custom DNS resolvers and transport adapters. Covers Session and AsyncSession, lazy multiplexed responses, streaming, HTTP/3, WebSockets, SSE, TLS backends, TLS impersonation (JA3 and JA4), OCSP and CRL revocation checks, SSRF prevention and safe session reuse.
---

# Niquests

Check the project's installed version and Python runtime. These patterns target Niquests 3.21.x. Keep the existing library unless a migration is intended. Before optimizing, identify which requests depend on each other, who owns the session and whose credentials it carries.

## Choose where to wait

| Workload | Start with |
| --- | --- |
| One buffered call | `niquests.get(url)` or `await niquests.aget(url)` |
| Pagination, login followed by reads, any request that depends on the previous result | One ordinary `Session` or `AsyncSession`. Resolve the dependency first. |
| Independent sync calls to an HTTP/2 or HTTP/3 peer | `Session(multiplexed=True)`. Submit a batch before touching status, headers or body. |
| Independent async calls, including mixed origins or HTTP/1.1 | One ordinary `AsyncSession`. Use `asyncio.gather` for small batches, `asyncio.as_completed` for early results, fixed workers for large inputs. |
| Decide which response to resolve after submission | `multiplexed=True` and `s.gather(chosen)` or `await s.gather(chosen)` on the submitting session. |
| Large or incremental bodies | `stream=True`. Keep the response context open through the last read. |

**HTTP/2 and HTTP/3 are already eligible.** `multiplexed=True` enables lazy resolution. HTTP/1.1 may return immediately usable responses and serialize a submission loop. Check `r.lazy` before resolution and `r.http_version` afterwards. A loop of ordinary `await s.get(...)` calls is sequential.

- `asyncio.gather` schedules awaitables. Niquests `s.gather(*responses)` resolves existing objects in place and returns `None`. Await it with `AsyncSession`. Passing no responses drains the session, including unrelated work.
- Accessing `r.status_code`, testing `if r` or logging an unresolved response can block sync code or raise `MultiplexingError` in async code. Resolve first. `r.raise_for_status()` is synchronous in both clients and accepts redirects.

## Read the right response type

For runnable async scripts include `asyncio.run(main())`. Inside a running event loop, await the coroutine directly.

| Request after any gather | Body access | Cleanup |
| --- | --- | --- |
| `s.get(url)` or `await s.get(url)` | Buffered `Response`. Use `r.json()`, `r.text` or `r.content` synchronously. | Already read |
| `s.get(url, stream=True)` | `for part in r.iter_content(65536)` | `with r` |
| `await s.get(url, stream=True)` | `async for part in await r.iter_content(65536)`, `async for line in r.iter_lines()` or `await r.json()` | `async with r` |

## Reuse connections safely

- Create async sessions on the serving loop, outside hot loops. Close only sessions you own. Finish or close streams even on early return and cancellation.
- Separate sessions for different trust settings, client certificates or stateful logins. For a shared stateless API, start with an empty jar, set `allow_incoming_cookies=False` at construction and pass each user's authorization on the request. Verify isolation with two synthetic users.
- `base_url` is a prefix. Absolute URLs can leave it. Use fixed routes and `params=` for input. Keep credentials off unrelated requests. For destination-sensitive requests use `allow_redirects=False` and check the status before consuming or following.
- Keep TLS verification and hostname checks enabled. Fix the trust configuration instead of suppressing warnings. Use explicit timeouts, bounded work and a retry policy compatible with the operation. Keep credentials, cookies and sensitive bodies out of logs and examples.

## Read only what the task needs

- [Concurrency](references/concurrency.md) — named vs ready results, bounded batches, cancellation, HTTP/1.1 fallback.
- [Sessions](references/sessions.md) — constructors, request overrides, pool sizes, keep-alive, FastAPI ownership, mounts.
- [Request policy](references/policy.md) — sensitive destinations, environment settings, retries, deadlines, limiters and hooks.
- [Streaming](references/streaming.md) — decoded and raw readers, size limits, uploads, progress and replay.
- [Transport](references/transport.md) — HTTP selection, QUIC discovery, DNS routing, TLS impersonation with BoringSSL, certificate pinning, OCSP and CRL checks.
- [Extend Niquests](references/extending.md) — build a NoPrivateIpResolver, customize HTTPAdapter or implement a URL scheme with BaseAdapter.
- [Event APIs and runtimes](references/runtimes.md) — WebSockets, SSE, Pyodide and WASI.
- [Application tests and diagnostics](references/testing.md) — WSGI, ASGI, local peers, exceptions and performance checks.
- [Migration](references/migration.md) — preserve the behavior of HTTPX, aiohttp or Requests.

Check unfamiliar options with `inspect.signature` in the target environment. Use `python -m niquests.help` for installed backends and the [docs index](https://niquests.readthedocs.io/en/latest/llms.txt) for more examples. Verify changed behavior with a local app or peer. For performance claims report the workload, observed protocol and results.
