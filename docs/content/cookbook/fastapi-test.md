# Test FastAPI and Flask without a server { #test-a-fastapi-endpoint }

Keep an order endpoint compatible while moving from Flask to FastAPI. Run the same checks against both apps with a synchronous session. The async tab tests FastAPI directly.

```sh
pip install niquests fastapi flask
```

=== "Sync"

    ```{.python .record-fastapi-test}
    from fastapi import FastAPI
    from flask import Flask, request
    from pydantic import BaseModel, Field
    from niquests import Session

    legacy = Flask(__name__)
    app = FastAPI()


    @legacy.post("/orders")
    def submit():
        quantity = request.json["quantity"]
        if quantity <= 0:
            return {"error": "Empty order"}, 422
        return {"accepted": quantity}, 201


    class Order(BaseModel):
        quantity: int = Field(gt=0)


    @app.post("/orders", status_code=201)
    async def create_order(order: Order):
        return {"accepted": order.quantity}


    for application in (legacy, app):
        with Session(app=application) as client:
            valid = client.post("/orders", json={"quantity": 3})
            assert valid.status_code == 201
            assert valid.json() == {"accepted": 3}

            invalid = client.post("/orders", json={"quantity": 0})
            assert invalid.status_code == 422
            print(type(application).__name__, valid.status_code, invalid.status_code)
    ```

=== "Async"

    ```{.python .record-fastapi-test_async}
    import asyncio
    from fastapi import FastAPI
    from pydantic import BaseModel, Field
    from niquests import AsyncSession

    app = FastAPI()


    class Order(BaseModel):
        quantity: int = Field(gt=0)


    @app.post("/orders", status_code=201)
    async def create_order(order: Order):
        return {"accepted": order.quantity}


    async def main():
        async with AsyncSession(app=app) as client:
            valid = await client.post("/orders", json={"quantity": 3})
            assert valid.status_code == 201
            assert valid.json() == {"accepted": 3}

            invalid = await client.post("/orders", json={"quantity": 0})
            assert invalid.status_code == 422
            print(valid.status_code, invalid.status_code)


    asyncio.run(main())
    ```

## What to expect

The sync script prints `Flask 201 422` and `FastAPI 201 422`. The async script prints `201 422`. Try changing the second quantity to one. The order will be accepted and the check for a validation error will fail.

In your own test suite, import the application and move the assertions into a test function. In-process calls cover the application. Use a listening server to check TLS or connection handling.

[Use Niquests as a FastAPI dependency](fastapi-dependency.md) · [Test ASGI and WSGI apps](../guide/testing.md) · [Test an API client with pytest](pytest-client.md)
