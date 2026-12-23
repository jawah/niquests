# Event hooks and middleware { #hooks-and-middleware }

## Event hooks

Hooks let you observe the request at different stages. A response hook can print the final status and URL for every request in a session.

```{.python .play}
import niquests

def log_response(response, **kwargs):
    print(response.status_code, response.url)

with niquests.Session() as s:
    s.hooks["response"].append(log_response)
    r = s.get("https://httpbingo.org/get")
```

| Hook | When it runs |
| --- | --- |
| `pre_request` | The prepared request can still be changed. |
| `pre_send` | A connection has been selected and `conn_info` is available. Leave the request unchanged. |
| `on_upload` | A body block has been transmitted. Read `upload_progress` and keep the handler short. |
| `early_response` | The server sent an informational response such as 103 Early Hints. |
| `response` | The final `Response` is available. |

For a single request, pass one callback or a list of callbacks. Niquests runs them in order.
Each receives the event object and any event-specific keyword arguments. Returning a value
replaces the object passed to the next hook. Returning `None` leaves it in place.
Unhandled exceptions propagate to the caller.

```{.python .play}
import niquests

def log_url(response, **kwargs):
    print(response.url)

def log_status(response, **kwargs):
    print(response.status_code)

niquests.get("https://httpbingo.org/get", hooks={"response": [log_url, log_status]})
```

Retrieve connection information immediately before a request is sent:

=== "Sync"

    ```{.python .record-pre-send}
    import niquests

    def print_connection(request, **kwargs):
        print(request.conn_info.http_version.value)

    response = niquests.get(
        "https://httpbingo.org/get",
        hooks={"pre_send": [print_connection]},
    )
    ```

=== "Async"

    ```{.python .record-pre-send_async}
    import asyncio
    import niquests


    async def main():
        async def print_connection(request, **kwargs):
            print(request.conn_info.http_version.value)

        async with niquests.AsyncSession() as session:
            response = await session.get(
                "https://httpbingo.org/get",
                hooks={"pre_send": [print_connection]},
            )


    asyncio.run(main())
    ```

Here, `request` is the `PreparedRequest` and
`conn_info` contains a
`ConnectionInfo`.
You can explore the following data in it.

- **certificate_der**: The peer certificate in DER format (binary)
- **certificate_dict**: The peer certificate as returned by
  `ssl.SSLSocket.getpeercert(binary_form=False)`.
- **tls_version**: TLS version.
- **cipher**: Cipher used.
- **http_version**: HTTP version that is about to be used.
- **destination_address**: The remote peer address given to us by the DNS resolver.
- **issuer_certificate_der**: Immediate issuer (in the TLS certificate chain) in DER format (binary)
- **issuer_certificate_dict**: Immediate issuer (in the TLS certificate chain) as a dictionary
- **established_latency**: The amount of time consumed to get an ESTABLISHED network link.
- **resolution_latency**: The amount of time consumed for the hostname resolution.
- **tls_handshake_latency**: The amount of time consumed for the TLS handshake completion.
- **request_sent_latency**: The amount of time consumed to encode and send the whole request through the socket.

!!! warning

    Depending on the platform and interpreter, some values may always be
    `None`. For example,
    `certificate_dict` may be unavailable on macOS.

Typical uses include displaying connection diagnostics in command-line applications,
collecting telemetry, and debugging transport behavior.

!!! note

    `AsyncSession` accepts both synchronous callbacks and
    coroutine functions. `Session` accepts synchronous callbacks only.

## Class-based hooks

*Added in 3.16.0.*

Use a class to share state across requests or group several callbacks. Subclass [`LifeCycleHook`](../api/hooks.md#niquests.hooks.LifeCycleHook) for a synchronous session or [`AsyncLifeCycleHook`](../api/hooks.md#niquests.hooks.AsyncLifeCycleHook) for an async session.

### Single middleware

Override the events you need. This hook logs the negotiated HTTP version before Niquests sends the request.

```{.python .record-connection-hook}
import asyncio
from niquests import AsyncSession, AsyncLifeCycleHook

class ConnectionLogger(AsyncLifeCycleHook):
    async def pre_send(self, prepared_request, **kwargs) -> None:
        # Inspect the connection info before the request is sent
        print(f"Connected to: {prepared_request.conn_info.http_version.value}")

async def main():
    async with AsyncSession() as s:
        # Pass an instance of your hook class
        await s.get("https://httpbingo.org/get", hooks=ConnectionLogger())

if __name__ == "__main__":
    asyncio.run(main())
```

### Combining middleware

Middleware classes can be combined using the `+` operator. This allows you to chain multiple hooks together, mixing synchronous and asynchronous logic. They are executed in the order they are added.

```{.python .record-combine-hooks}
import asyncio
import typing
from niquests import AsyncSession, AsyncLifeCycleHook, LifeCycleHook, Response

class RequestTracer(AsyncLifeCycleHook):
    async def pre_send(self, prepared_request, **kwargs) -> None:
        print(f"[Trace] Sending request to {prepared_request.url}")

class ResponseModifier(AsyncLifeCycleHook):
    async def response(self, response: Response, **kwargs: typing.Any) -> Response | None:
        print(f"[Mod] Received response with status {response.status_code}")
        return response

class SyncAuditLog(LifeCycleHook):
    def pre_send(self, prepared_request, **kwargs) -> None:
        print("[Audit] Sync check triggered", prepared_request.conn_info.http_version.value)

async def main():
    # Combine: Tracer -> Modifier -> Audit
    # The hooks will be executed in this sequence for every event they implement.
    middleware_chain = RequestTracer() + ResponseModifier() + SyncAuditLog()

    async with AsyncSession() as s:
        await s.get("https://httpbingo.org/get", hooks=middleware_chain)

if __name__ == "__main__":
    asyncio.run(main())
```

!!! danger

    In synchronous multithreaded code, shared
    `LifeCycleHook` state must be thread-safe. Use appropriate
    locking when mutating shared state.

### Rate limiting

Niquests provides built-in rate limiters based on common algorithms. These are implemented as lifecycle hooks and can be passed directly to your session.

**Leaky Bucket Limiter**

Requests "leak" out at a constant rate. When a request arrives, it waits until enough time has passed since the last request to maintain the rate. This provides smooth, evenly-spaced requests.

=== "Sync"

    ```{.python .record-smooth-rate}
    from time import perf_counter
    import niquests

    limiter = niquests.LeakyBucketLimiter(rate=2)
    with niquests.Session(hooks=limiter) as session:
        start = perf_counter()
        for _ in range(4):
            r = session.get("https://httpbingo.org/get")
            print(round(perf_counter() - start, 2), r.status_code)
    ```

=== "Async"

    ```{.python .record-smooth-rate_async}
    import asyncio
    from time import perf_counter
    import niquests


    async def main():
        limiter = niquests.AsyncLeakyBucketLimiter(rate=2)
        async with niquests.AsyncSession(hooks=limiter) as session:
            start = perf_counter()
            for _ in range(4):
                r = await session.get("https://httpbingo.org/get")
                print(round(perf_counter() - start, 2), r.status_code)


    asyncio.run(main())
    ```

!!! note

    Rate limiters delay requests before sending them. If a server still returns HTTP 429, configure a [retry policy](../cookbook/retries.md) that respects `Retry-After`.

**Token Bucket Limiter**

Tokens are added to a bucket at a constant rate up to a maximum capacity. Each request consumes one token. This allows bursts up to the bucket capacity while maintaining a long-term rate limit.

=== "Sync"

    ```{.python .record-burst-rate}
    from time import perf_counter
    import niquests

    limiter = niquests.TokenBucketLimiter(rate=2, capacity=2)
    with niquests.Session(hooks=limiter) as session:
        start = perf_counter()
        for _ in range(4):
            r = session.get("https://httpbingo.org/get")
            print(round(perf_counter() - start, 2), r.status_code)
    ```

=== "Async"

    ```{.python .record-burst-rate_async}
    import asyncio
    from time import perf_counter
    import niquests


    async def main():
        limiter = niquests.AsyncTokenBucketLimiter(rate=2, capacity=2)
        async with niquests.AsyncSession(hooks=limiter) as session:
            start = perf_counter()
            for _ in range(4):
                r = await session.get("https://httpbingo.org/get")
                print(round(perf_counter() - start, 2), r.status_code)


    asyncio.run(main())
    ```

**Choosing Between Algorithms**

- Use **LeakyBucketLimiter** when you need smooth, evenly-spaced requests (e.g., polling an API).
- Use **TokenBucketLimiter** when you want to allow bursts while respecting a long-term rate (e.g., batch operations with quiet periods).

**Combining with Retry**

Rate limiters are proactive (throttle before sending), while `RetryConfiguration` is reactive (retry after failure). You can combine both for robust rate limit handling:

=== "Sync"

    ```{.python .record-retry-limit}
    import niquests

    limiter = niquests.LeakyBucketLimiter(rate=2)
    retry = niquests.RetryConfiguration(
        total=1,
        status_forcelist=[429],
        respect_retry_after_header=True,
        raise_on_status=False,
    )
    with niquests.Session(hooks=limiter, retries=retry) as session:
        # This endpoint always returns 429, even on the second attempt.
        r = session.get("https://httpbingo.org/status/429")
        print(r.status_code)
    ```

=== "Async"

    ```{.python .record-retry-limit_async}
    import asyncio
    import niquests


    async def main():
        limiter = niquests.AsyncLeakyBucketLimiter(rate=2)
        retry = niquests.RetryConfiguration(
            total=1,
            status_forcelist=[429],
            respect_retry_after_header=True,
            raise_on_status=False,
        )
        async with niquests.AsyncSession(hooks=limiter, retries=retry) as session:
            # This endpoint always returns 429, even on the second attempt.
            r = await session.get("https://httpbingo.org/status/429")
            print(r.status_code)


    asyncio.run(main())
    ```

## Next steps

- [Log outgoing requests and response times](../cookbook/request-log.md)
- [Trace requests with OpenTelemetry](../extensions/tracing.md)
- [Write an authentication handler](custom-auth.md)
- [Handle timeouts and errors](errors.md)
- [Hooks and limiters API](../api/hooks.md)
