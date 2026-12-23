# Network timings { #connection-pools-and-timings }

[Follow a request through DNS, connection setup and HTTP](../tools/lifecycle.md).

## Inspect network timings

`response.elapsed` measures the time until a response is available. If you stream the body, the time you spend reading it later is separate. Use `response.conn_info` to inspect DNS, connection, TLS and request transmission timings.

=== "Sync"

    ```{.python .record-connection-timings}
    import niquests

    with niquests.Session() as session:
        response = session.get("https://httpbingo.org/get")
        print(response.conn_info.resolution_latency)
        print(response.conn_info.tls_handshake_latency)
    ```

=== "Async"

    ```{.python .record-connection-timings_async}
    import asyncio
    import niquests


    async def main():
        async with niquests.AsyncSession() as session:
            response = await session.get("https://httpbingo.org/get")
            print(response.conn_info.resolution_latency)
            print(response.conn_info.tls_handshake_latency)


    asyncio.run(main())
    ```

Each response has its own connection information. Compare the same fields across requests to see when the session reused a connection.

### Compare a new connection with a reused connection

Send two requests to the same origin. On a reused connection the transport can report zero time for a new handshake. The server may also close the connection between requests.

```{.python .record-timings}
from niquests import Session

with Session() as session:
    for number in (1, 2):
        print("Request", number)
        response = session.get("https://httpbingo.org/get")
        info = response.conn_info
        print("  DNS", info.resolution_latency)
        print("  TLS", info.tls_handshake_latency)
        print("  Response", response.elapsed)
```

To export timings alongside your application traces, see [OpenTelemetry instrumentation](../extensions/tracing.md).

## Next steps

- [Diagnose a slow request](../cookbook/diagnose.md)
- [Size a connection pool](pooling.md)
- [Follow a request step by step](../tools/lifecycle.md)
- [Request and response API](../api/models.md)
