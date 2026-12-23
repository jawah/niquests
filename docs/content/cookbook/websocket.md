# Receive order notifications over a WebSocket { #keep-a-websocket-open }

Follow an order from queue to shipment on one connection. A public echo service sends your two sample notifications back to you. Only send sample data.

```sh
pip install "niquests[ws]"
```

After a successful handshake, `response.extension` gives you the WebSocket interface (`ws`) for sending and receiving messages.

=== "Sync"

    ```{.python .play}
    import json
    from niquests import Session

    url = "wss://httpbingo.org/websocket/echo"
    with Session(timeout=15) as session:
        response = session.get(url)
        ws = response.extension
        if ws is None:
            raise ConnectionError("WebSocket upgrade refused")
        try:
            for state in ("queued", "shipped"):
                ws.send_payload(json.dumps({"order": 42, "status": state}))
                message = ws.next_payload()
                if message is None:
                    break
                event = json.loads(message)
                print("Order", event["order"], event["status"])
        finally:
            ws.close()
    ```

=== "Async"

    ```{.python .play}
    import asyncio
    import json
    from niquests import AsyncSession


    async def main():
        url = "wss://httpbingo.org/websocket/echo"
        async with AsyncSession(timeout=15) as session:
            response = await session.get(url)
            ws = response.extension
            if ws is None:
                raise ConnectionError("WebSocket upgrade refused")
            try:
                for state in ("queued", "shipped"):
                    await ws.send_payload(json.dumps({"order": 42, "status": state}))
                    message = await ws.next_payload()
                    if message is None:
                        break
                    event = json.loads(message)
                    print("Order", event["order"], event["status"])
            finally:
                await ws.close()


    asyncio.run(main())
    ```

## Adapt the consumer

You should see `Order 42 queued` and `Order 42 shipped`. Change the status strings to try your own events.

With a real order feed, replace the echo URL and send the subscription message once. Keep calling `next_payload()` until the service closes the connection and returns `None`. If you reconnect, send the subscription again.

[WebSocket backends](../guide/websockets.md) · [Receive one-way events](../guide/sse.md)
