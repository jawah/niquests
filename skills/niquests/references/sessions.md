# Configure Session and AsyncSession

Start with the few arguments the caller needs. The two constructors share these keyword names in Niquests 3.21.x. Use `s.get(...)` on either session. The async form is `await s.get(...)`. The top-level shortcut is `await niquests.aget(...)`.

## Session defaults and per-request choices

This helper owns a synchronous session. It preserves Niquests' default headers, scopes the URL prefix to the client and overrides one query parameter for a single call.

```python
from niquests import Session


def list_projects(api_root):
    with Session(base_url=api_root, params={"limit": 20}, timeout=(3, 10)) as s:
        s.headers.update({"Accept": "application/json"})
        response = s.get("/projects", params={"limit": 50})
        response.raise_for_status()
        return response.json()
```

| Constructor keyword | How Niquests uses it |
| --- | --- |
| `base_url` | Prefix for relative URLs. `https://service.example/v1` plus `/projects` keeps `/v1/projects`. An absolute URL can go elsewhere. |
| `headers`, `params` | Request mappings override matching session keys. A value of `None` removes a merged key. Constructor `headers=` replaces the initial defaults. Use `s.headers.update(...)` to extend them. |
| `auth`, `cookies` | Supply an auth tuple or auth handler and a mapping or cookie jar. `AsyncSession` supports async auth too. Keep unrelated users in separate sessions. |
| `allow_incoming_cookies=True` | Set to `False` to ignore incoming `Set-Cookie` while continuing to send explicitly supplied cookies. |
| `json_encoder` | Callable producing text or bytes for `json=`. Use `data=` for an already encoded body. |
| `timeout`, `retries=0` | Session timeout when a request omits one. Use `(connect, read)` or `TimeoutConfiguration`. For retry policy pass `RetryConfiguration`. |
| `hooks` | Event mapping or `LifeCycleHook`. Use async callbacks or `AsyncLifeCycleHook` for the async client. |

## Connections and routing

| Constructor keyword | When to set it |
| --- | --- |
| `multiplexed=False` | Enable for deferred response scheduling on HTTP/2 or HTTP/3. |
| `disable_http1`, `disable_http2`, `disable_http3` | Exclude specific HTTP versions. All three default to `False`. |
| `pool_connections=10`, `pool_maxsize=10` | Retained origin pools per adapter and connection capacity per origin pool, respectively. Multiple streams can share one connection. |
| `keepalive_delay=600`, `keepalive_idle_window=60` | The first limits connection age for reuse. The second sets how long an HTTP/2+ connection must be idle before a ping. Both use seconds. Active requests can finish. |
| `quic_cache_layer` | Supply a shared store of HTTP/3 endpoint capabilities. The built-in store exposes `add_domain` and `exclude_domain`. |
| `resolver`, `happy_eyeballs=False` | Pass a resolver URL or matching sync/async resolver. Enable address racing when DNS yields several candidates. |
| `disable_ipv4`, `disable_ipv6`, `source_address` | Select one address family or bind to `(local_ip, 0)`. Leave at least one family enabled. |
| `proxies` | Map destination schemes to proxy URLs. Check environment settings too. |
| `verify`, `cert` | Server trust and optional client identity. Verification defaults to enabled. |
| `tls_configuration`, `revocation_configuration` | Use `TLSConfiguration` and `RevocationConfiguration` for transport policy. Preserve the project's certificate checks. |
| `app` | Mount a WSGI or ASGI app. Only ASGI works with `AsyncSession`. |

## Put the option on the right object

- On the request use `stream=True`, `allow_redirects=False`, `json=`, `data=`, `files=` or `override_scheme=`. A session configured with `base_url` can request `s.get("/events", override_scheme="sse")`. Use `s.request(method, url, ...)` for a custom method.
- On the session instance use `s.trust_env = False` to opt out of environment settings such as proxies and netrc, or `s.max_redirects = 5` to change the redirect ceiling. Neither is a constructor keyword.
- To inspect the merged URL and headers use `s.prepare_request(niquests.Request("GET", "/projects"))`. For ordinary calls prefer `s.get` or `s.request` so Niquests also handles environment merging, timeouts and async auth. Never log credentials.
- `s.mount("https://api.example/", adapter)` registers a transport. The longest matching URL prefix wins. Include the trailing slash for an origin. Use a matching sync or async adapter and check `s.get_adapter(url)`. Mount before sending. Prefix matching alone cannot enforce destination policy.

## Reuse a session in a service

Check the installed FastAPI version before choosing a dependency pattern. Each worker should open one session at startup and close it at shutdown.

- With FastAPI 0.166.0+ (Python 3.11+), define an async generator `get_client` that enters `async with AsyncSession(...) as client` and yields `client`. Inject it with `Annotated[AsyncSession, Depends(get_client, scope="lifespan")]`. See the [complete example](https://niquests.readthedocs.io/en/latest/cookbook/fastapi-dependency/).
- Earlier FastAPI versions can silently treat that scope as per-request. Use `FastAPI(lifespan=lifespan)`, yield `{"client": client}` from the lifespan context manager and return `request.state.client` in a regular dependency.

For a stateless upstream set `allow_incoming_cookies=False` and keep per-user headers on the individual request. This option leaves existing and explicitly supplied cookies intact. Isolate stateful logins and client certificates in separate sessions. Avoid changing shared headers, auth, adapters or trust settings while serving traffic.

For frequent connections to many origins, check for pool eviction before increasing `pool_connections`. For one busy origin, check for unfinished streams and the negotiated HTTP version before increasing `pool_maxsize`. Inspect `repr(s)` locally if the pool state is relevant. Bound application work separately, especially when many streams share one connection.
