# Log outgoing requests and response times

Find out which API calls a script makes without adding print statements to every function. Install a pair of hooks once on the session.

=== "Sync"

    ```{.python .record-request-log}
    from urllib.parse import urlsplit
    from niquests import LifeCycleHook, Session


    class RequestLog(LifeCycleHook):
        def pre_send(self, prepared_request, **kwargs):
            host = urlsplit(prepared_request.url).hostname
            print("Sending", prepared_request.method, host)

        def response(self, response, **kwargs):
            print("Received", response.status_code, response.elapsed)

    with Session(base_url="https://httpbingo.org", hooks=RequestLog(), timeout=10) as api:
        api.get("/status/200")
        api.get("/status/404")
    ```

=== "Async"

    ```{.python .record-request-log_async}
    import asyncio
    from urllib.parse import urlsplit
    from niquests import AsyncLifeCycleHook, AsyncSession


    class RequestLog(AsyncLifeCycleHook):
        async def pre_send(self, prepared_request, **kwargs):
            host = urlsplit(prepared_request.url).hostname
            print("Sending", prepared_request.method, host)

        async def response(self, response, **kwargs):
            print("Received", response.status_code, response.elapsed)


    async def main():
        async with AsyncSession(base_url="https://httpbingo.org", hooks=RequestLog(), timeout=10) as api:
            await api.get("/status/200")
            await api.get("/status/404")


    asyncio.run(main())
    ```

## Read the log

Each request prints its method and destination host. Each response prints its status and elapsed time. The second call deliberately returns `404`. In a real application, you can route these fields to your logger.

The hook omits headers, query strings and bodies so it doesn’t log tokens or submitted data. `response.elapsed` measures time until the response is available. A streamed download can continue after that.

[Class-based hooks](../guide/hooks.md#class-based-hooks) · [Diagnose a slow request](diagnose.md)
