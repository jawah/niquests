# Stay signed in across requests

Call a profile endpoint before and after signing in. The small FastAPI app issues a sample cookie in memory, so you can try this without any credentials.

```sh
pip install niquests fastapi
```

=== "Sync"

    ```{.python .record-login}
    from fastapi import Cookie, FastAPI, Response
    from niquests import Session

    app = FastAPI()


    @app.post("/login")
    async def login():
        response = Response(status_code=204)
        response.set_cookie("session_id", "demo")
        return response


    @app.get("/profile")
    async def profile(session_id: str | None = Cookie(default=None)):
        return {"name": "Ada" if session_id == "demo" else "Guest"}

    with Session(app=app) as client:
        print(client.get("/profile").json()["name"])
        client.post("/login").raise_for_status()
        print(client.get("/profile").json()["name"])
    ```

=== "Async"

    ```{.python .record-login_async}
    import asyncio
    from fastapi import Cookie, FastAPI, Response
    from niquests import AsyncSession

    app = FastAPI()


    @app.post("/login")
    async def login():
        response = Response(status_code=204)
        response.set_cookie("session_id", "demo")
        return response


    @app.get("/profile")
    async def profile(session_id: str | None = Cookie(default=None)):
        return {"name": "Ada" if session_id == "demo" else "Guest"}


    async def main():
        async with AsyncSession(app=app) as client:
            before = await client.get("/profile")
            print(before.json()["name"])
            login = await client.post("/login")
            login.raise_for_status()
            after = await client.get("/profile")
            print(after.json()["name"])


    asyncio.run(main())
    ```

## Follow the cookie

The first call prints `Guest`. Niquests stores the `Set-Cookie` from the login response and sends the cookie on the next matching request. That call prints `Ada`.

The sample app skips credential checks to isolate cookie handling. In a real client, use a separate session for each signed-in user.

[Manage cookies](../guide/cookies.md) · [Authentication](../user/authentication.md)
