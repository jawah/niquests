# Request and failure policy

## Keep the destination and identity together

For applications that fetch URLs, see [filtering addresses during connection setup](extending.md#filter-dns-answers) for one layer of SSRF prevention.

For a service client, configure `base_url` from trusted settings and pass input as data. This helper expects an ordinary `AsyncSession` for one HTTPS API. The caller supplies its authorization value per request. A redirect is an unexpected result for this endpoint.

```python
from niquests.exceptions import HTTPError


async def search_projects(session, query, authorization):
    r = await session.get(
        "/projects",
        params={"q": query},
        headers={"Authorization": authorization},
        allow_redirects=False,
        timeout=(3, 10),
    )
    r.raise_for_status()
    if r.status_code != 200:
        raise HTTPError(f"Expected 200, got {r.status_code}", response=r)
    return r.json()
```

- `base_url` joins relative paths. An absolute URL selects its own destination. Use a separate client for arbitrary external URLs, without application credentials, cookies, client certificates or implicit netrc auth. Follow the application's allowed schemes, origins, ports and network egress policy. A string prefix check or a preliminary DNS lookup alone is insufficient.
- Native GET follows redirects by default. HEAD normally does not. For a restricted destination use `allow_redirects=False`. If redirects are required, validate each resolved destination before sending anything else. Decide which headers and identity it may receive. Bound the hops. Inspect `r.history` for diagnosis after automatic redirects. A 307 or 308 can replay the request body.
- Keep the cookie jar's domain and path rules. For a shared stateless service use `allow_incoming_cookies=False` from construction. For stateful clients, isolate each user's session. Never copy inbound headers wholesale into an outbound request.
- Native sessions default to `trust_env=True`. Check netrc, proxy settings, `NO_PROXY`, `REQUESTS_CA_BUNDLE` and `CURL_CA_BUNDLE`. A CA environment variable can override the session default when request `verify` is omitted or `True`. Set `s.trust_env = False` only when explicitly managing those settings. Preserve required enterprise proxies and trust roots. `NIQUESTS_DNS_URL` is read separately during resolver creation.
- Keep certificate and hostname validation on. For a private service configure the intended CA with `verify=ca_path` and use the hostname on its certificate. Separate sessions for different trust or client identity policies. See [TLS and routing](transport.md).

## Preserve the request

Use `params=` for query fields, `json=` for JSON, `data=` for form mappings, exact bytes or a raw file and `files=` for multipart. Let Niquests generate multipart boundaries. For repeated query values with session defaults use `params={"tag": ["one", "two"]}`. A list of pairs replaces session parameters. Use `s.request(method, url, ...)` for unusual methods and `s.query(...)` only for a service implementing HTTP QUERY.

Use `s.prepare_request(niquests.Request(...))` to inspect merged defaults without consuming a streaming body. For low-level `s.send` preserve environment merging, TLS, proxies, streaming and explicit timeouts. Avoid mutating serialized bytes after calculating length or authentication.

## Separate read timeouts from deadlines

`timeout=(3, 15)` provides separate connect and read limits. The request falls back to the session timeout when passed `None`. With neither specified, Niquests 3.21.x uses 30 seconds for GET, HEAD and OPTIONS, and 120 for POST, PUT, DELETE, PATCH and QUERY. These values do not impose an overall deadline on redirects, retries or body iteration.

On Python 3.11+ put `async with asyncio.timeout(seconds)` **outside** the whole async operation when a wall-clock deadline is required. Handle the resulting `TimeoutError` outside that scope. Preserve cancellation and close response contexts. For synchronous retries check the remaining time before each attempt and each sleep. A thread future timing out does not stop a blocking request.

## Decide whether another attempt is allowed

For a read-only service where retrying temporary failures is appropriate, this example returns a configured session. The caller owns it and uses `with read_client(origin) as s`.

```python
from niquests import LeakyBucketLimiter, RetryConfiguration, Session


def read_client(origin):
    policy = RetryConfiguration(
        total=2,
        allowed_methods={"GET", "HEAD"},
        status_forcelist={429, 502, 503, 504},
        backoff_factor=0.5,
        respect_retry_after_header=True,
        raise_on_status=False,
    )
    return Session(
        base_url=origin, timeout=(3, 10), retries=policy,
        hooks=LeakyBucketLimiter(rate=5),
    )
```

- Two retries permit up to three attempts for the operation covered by that retry policy. With `raise_on_status=False`, handle the final status, including 429 or 503. With status raising enabled, exhaustion can surface as `RetryError`.
- Choose one owner for retries. Count any outer queue or framework retries. If a requested delay exceeds the remaining budget, defer the job or return a failure. Never retry indefinitely.
- A method allowlist alone cannot prove a write is safe. Confirm service semantics, idempotency guarantees and body replayability. After an ambiguous write failure, reconcile with the service before repeating it.
- A session limiter paces application requests. Transport retries and other workers or processes may share the same service quota. A worker count bounds in-flight work. For async sessions use `AsyncLeakyBucketLimiter` or `AsyncTokenBucketLimiter`. Choose a token bucket only when bursts are permitted.

## Observe without changing the result

Use `hooks={"response": callback}` on a request or append to `s.hooks["response"]`. Accept the event object and `**kwargs`. Return `None` for an observer. A non-None return value can replace the object. Exceptions can propagate to the caller.

Prefer a route label, method, status, negotiated version and duration for metrics. Exclude credentials, cookies, query strings, bodies and raw exception text from routine logs. Check tracing exporters too. For a streamed transfer measure to the last byte separately from time to headers.

Use `pre_request` for prepared-request policy, `pre_send` for connection metadata, `on_upload` for `upload_progress`, `early_response` for informational responses and `response` for the final response of an exchange. A hook that reads the body can defeat streaming. For multi-event middleware inspect `LifeCycleHook` and `AsyncLifeCycleHook`. For existing OpenTelemetry deployments check `opentelemetry-instrumentation-niquests`.

Further guidance on [destination restrictions](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html), [safe logging](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html) and [retry semantics](https://www.rfc-editor.org/rfc/rfc9110.html#section-9.2.2).
