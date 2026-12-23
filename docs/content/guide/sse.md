# Server-sent events (SSE) { #server-sent-events }

## Read an SSE stream { #server-sent-events-sse }

*Added in 3.11.2.*

Use server-sent events (SSE) to receive a sequence of messages over a single HTTP connection.

### Starting example

Open a stream of three events. `next_payload()` gives you one event at a time. When the stream ends it returns `None`.

=== "Sync"

    ```{.python .play}
    from niquests import Session

    with Session() as s:
        r = s.get("sse://httpbingo.org/sse?count=3&duration=1")
        while True:
            event = r.extension.next_payload()
            if event is None:
                break
            print(event.event, event.data)
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    from niquests import AsyncSession


    async def main():
        async with AsyncSession() as s:
            r = await s.get("sse://httpbingo.org/sse?count=3&duration=1")
            while True:
                event = await r.extension.next_payload()
                if event is None:
                    break
                print(event.event, event.data)


    asyncio.run(main())
    ```

The `sse://` scheme indicates the intent to consume an SSE endpoint.

!!! note

    `sse://` uses `https://` underneath. For an unencrypted
    connection, use `psse://`.

The interface resembles the WebSocket implementation, except that
`next_payload`
returns a `ServerSentEvent` object by default.

### Extracting raw events

If a server uses custom fields or a nonstandard line format, pass `raw=True`
to retrieve a string instead of a
`ServerSentEvent` object:

=== "Sync"

    ```{.python .play}
    from niquests import Session

    with Session() as session:
        r = session.get("sse://httpbingo.org/sse?count=3&duration=1")
        while True:
            raw = r.extension.next_payload(raw=True)
            if raw is None:
                break
            print(raw)
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    from niquests import AsyncSession


    async def main():
        async with AsyncSession() as session:
            r = await session.get("sse://httpbingo.org/sse?count=3&duration=1")
            while True:
                raw = await r.extension.next_payload(raw=True)
                if raw is None:
                    break
                print(raw)


    asyncio.run(main())
    ```

!!! warning

    As with WebSocket,
    `next_payload`
    may return `None` when the
    server terminates the stream.

### Interrupt the stream

A server may send events forever. Always close the SSE extension when you stop
consuming it so the remote peer is notified.

The server offers five events. Read just two, then close the stream in a `finally` block so it also closes if the loop raises an exception.

=== "Sync"

    ```{.python .play}
    from niquests import Session

    url = "sse://httpbingo.org/sse?count=5&duration=2"
    with Session() as session:
        response = session.get(url)
        stream = response.extension
        try:
            for _ in range(2):
                event = stream.next_payload()
                if event is None:
                    break
                print(event.event, event.data)
        finally:
            stream.close()
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    from niquests import AsyncSession


    async def main():
        url = "sse://httpbingo.org/sse?count=5&duration=2"
        async with AsyncSession() as session:
            response = await session.get(url)
            stream = response.extension
            try:
                for _ in range(2):
                    event = await stream.next_payload()
                    if event is None:
                        break
                    print(event.event, event.data)
            finally:
                await stream.close()


    asyncio.run(main())
    ```

### ServerSentEvent

!!! note

    `next_payload`
    returns a `ServerSentEvent` by default, or
    `None` when the server terminates the event stream.

This object represents one parsed event and provides these attributes and methods:

- `payload.json()` to deserialize JSON data
- `payload.id` for the event ID
- `payload.data` for the raw message payload
- `payload.event` for the event type, such as `message` or `ping`
- `payload.retry` for the reconnection time

See the [ServerSentEvent implementation](https://github.com/jawah/urllib3.future/blob/main/src/urllib3/contrib/webextensions/sse.py) for details.

### Notes

SSE can use HTTP/1.1, HTTP/2, or HTTP/3. Features such as proxies, Happy
Eyeballs, and hooks remain available.

## Next steps

- [Stream a chat completion](../cookbook/chat.md)
- [Stream a download](streaming.md)
- [Exchange WebSocket messages](websockets.md)
- [Request and response API](../api/models.md)
