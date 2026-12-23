# Stream a chat completion with server-sent events { #read-a-streaming-chat-response }

Print an LLM reply one piece at a time. A small FastAPI endpoint sends three sample chunks in the OpenAI chat completions format. You can try the client without installing a model or supplying a key.

```sh
pip install niquests fastapi
```

=== "Sync"

    ```{.python .record-chat}
    import json
    from fastapi import FastAPI
    from fastapi.responses import StreamingResponse
    from niquests import Session

    app = FastAPI()


    @app.post("/v1/chat/completions")
    async def chat():
        async def events():
            for word in ("Hello", " world", "!"):
                chunk = {"choices": [{"delta": {"content": word}}]}
                yield f"data: {json.dumps(chunk)}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    body = {
        "model": "demo",
        "messages": [{"role": "user", "content": "Say hello."}],
        "stream": True,
    }
    with Session(app=app, timeout=60) as client:
        with client.post("sse://default/v1/chat/completions", json=body, stream=True) as response:
            response.raise_for_status()
            stream = response.extension
            if stream is None:
                raise ValueError("Expected an event stream")
            while True:
                event = stream.next_payload()
                if event is None or event.data == "[DONE]":
                    break
                for choice in event.json()["choices"]:
                    print(choice["delta"].get("content") or "", end="", flush=True)
            print()
    ```

=== "Async"

    ```{.python .record-chat_async}
    import asyncio
    import json
    from fastapi import FastAPI
    from fastapi.responses import StreamingResponse
    from niquests import AsyncSession

    app = FastAPI()


    @app.post("/v1/chat/completions")
    async def chat():
        async def events():
            for word in ("Hello", " world", "!"):
                chunk = {"choices": [{"delta": {"content": word}}]}
                yield f"data: {json.dumps(chunk)}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")


    async def main():
        body = {
            "model": "demo",
            "messages": [{"role": "user", "content": "Say hello."}],
            "stream": True,
        }
        async with AsyncSession(app=app, timeout=60) as client:
            response = await client.post("sse://default/v1/chat/completions", json=body)
            response.raise_for_status()
            stream = response.extension
            if stream is None:
                raise ValueError("Expected an event stream")
            try:
                while True:
                    event = await stream.next_payload()
                    if event is None or event.data == "[DONE]":
                        break
                    for choice in event.json()["choices"]:
                        print(choice["delta"].get("content") or "", end="", flush=True)
                print()
            finally:
                await stream.close()


    asyncio.run(main())
    ```

## Connect your own model

The script prints `Hello world!`. Niquests assembles each event, so the loop can read `delta.content` without splitting network chunks. An empty update adds no text. The `[DONE]` marker ends the loop.

Keep the client code starting at `body`. Remove `app=app` from the session, choose an installed model and set the endpoint to your provider’s address. Use `sse://` for HTTPS or `psse://` for local HTTP, such as `psse://127.0.0.1:11434/v1/chat/completions`. Add authorization if your service requires it.

[Read server-sent events](../guide/sse.md) · [Set timeouts](../guide/errors.md)
