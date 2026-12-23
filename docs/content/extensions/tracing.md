# OpenTelemetry tracing { #opentelemetry-instrumentation-niquests }

[opentelemetry-instrumentation-niquests](https://pypi.org/project/opentelemetry-instrumentation-niquests/) adds HTTP client spans and metrics to `Session` and `AsyncSession`. The examples use the OpenTelemetry SDK to print a span locally.

```sh
pip install opentelemetry-instrumentation-niquests opentelemetry-sdk
```

## Print a span

Run one example in a fresh Python process. The console exporter prints the span when the request finishes.

=== "Sync"

    ```{.python .record-tracing}
    import niquests
    from opentelemetry.instrumentation.niquests import NiquestsInstrumentor
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor

    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    NiquestsInstrumentor().instrument(tracer_provider=provider)

    response = niquests.get("https://httpbingo.org/get")
    print(response.status_code)
    ```

=== "Async"

    ```{.python .record-tracing_async}
    import asyncio
    import niquests
    from opentelemetry.instrumentation.niquests import NiquestsInstrumentor
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor

    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    NiquestsInstrumentor().instrument(tracer_provider=provider)


    async def main():
        async with niquests.AsyncSession() as session:
            response = await session.get("https://httpbingo.org/get")
            print(response.status_code)


    asyncio.run(main())
    ```

## Read connection data

Alongside the request duration, the instrumentation can report the peer address, TLS version and cipher, OCSP status and timings for DNS, TCP, TLS and request transmission. The available information depends on `response.conn_info`. See [network timings](../guide/timings.md) for what each phase measures.

If your application already uses OpenTelemetry auto-instrumentation, use its configured providers and exporters. The package registers itself for discovery.

!!! note "Lazy responses"

    With [multiplexing](../guide/multiplexing.md), the response may still be pending when the send operation ends. The span can contain connection information while the status code and response headers are still unavailable.

[Source and issues](https://github.com/abonur/opentelemetry-instrumentation-niquests) · [Network timings](../guide/timings.md) · [All extensions](../community/extensions.md)
