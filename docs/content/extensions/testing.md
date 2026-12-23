# HTTP testing { #niquests-mock }

[niquests-mock](https://pypi.org/project/niquests-mock/) lets you test how your code handles a specific HTTP response. For a test that also exercises your application’s routing and middleware, [call the WSGI or ASGI app directly](../guide/testing.md). Use a real server to test TLS and connection handling.

```sh
pip install niquests-mock pytest
```

## Use the pytest fixture

Save this example as `test_client.py`. The fixture registers a route for the test and checks whether the client called it.

```{.python .record-test_client}
import niquests


def test_missing_item(niquests_mock):
    url = "https://example.org/items/42"
    route = niquests_mock.get(url)
    route.respond(status_code=404)

    response = niquests.get(url)

    assert response.status_code == 404
    route.assert_called_once()
```

```sh
python -m pytest -q test_client.py
```

## Name a route

The decorator scopes the route to a single function. Use a name to look up the route later in the test.

```{.python .record-mock-route}
import niquests
import niquests_mock as nmock


@nmock.mock
def check_homepage():
    url = "https://example.org/"
    route = nmock.get(url, name="homepage").respond(status_code=200)
    response = niquests.get(url)
    route.assert_called_once()
    assert nmock.lookup("homepage") is route
    print(response.status_code)


check_homepage()
```

[Source and issues](https://github.com/0x12th/niquests-mock) · [Migrating requests-mock](requests.md#requests-mock) · [All extensions](../community/extensions.md)
