# Test a Python API client with pytest

Check what a client sends and how it handles a missing product. A local FastAPI route serves one product. The tests exercise request construction, JSON parsing and HTTP errors in memory.

```sh
pip install niquests fastapi pytest
```

```{.python .record-pytest-client}
import pytest
from fastapi import FastAPI, HTTPException
from niquests import HTTPError, Session

app = FastAPI()


@app.get("/products/{code}")
async def product(code: str, currency: str):
    if code != "tea":
        raise HTTPException(404, "Unknown product")
    return {"name": "Tea", "currency": currency}


def lookup(client, code):
    response = client.get(f"/products/{code}", params={"currency": "EUR"})
    response.raise_for_status()
    return response.json()


@pytest.fixture
def client():
    with Session(app=app) as session:
        yield session


def test_product(client):
    assert lookup(client, "tea") == {"name": "Tea", "currency": "EUR"}


def test_missing_product(client):
    with pytest.raises(HTTPError) as error:
        lookup(client, "coffee")
    assert error.value.response.status_code == 404


if __name__ == "__main__":
    import subprocess
    import sys

    subprocess.run([sys.executable, "-m", "pytest", "-q", __file__], check=True)
```

## Run the tests

Save the file and run it with Python. You should see `2 passed`. Try removing `params` from `lookup`. FastAPI will reject the request because the required currency is missing.

In your project, import the client function you want to test, save the tests as `test_products.py` and use your usual pytest command. The fixture closes each session after the test.

[Test a FastAPI or Flask endpoint](fastapi-test.md) · [Testing extensions](../extensions/testing.md)
