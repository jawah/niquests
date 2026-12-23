# Using Requests extensions

[Filter the compatibility table](../community/extensions.md#extensions-from-requests-to-niquests) to find your package. A dependency on Requests can still install Requests alongside Niquests.

- **Direct** means the documented use works with the same API.
- **Small change** means you need a session mixin or a change to the integration.
- **Patch required** means you need to adapt the library or its imports.
- **Unsupported** means you need another approach.

!!! warning "Keep patches isolated"

    Some historical examples replace entries in `sys.modules` or change a class for the whole Python process. Run each workaround in a separate test environment. Check the imports and hooks against your installed versions before using them.

## requests-cache

**Small change** · [Reuse HTTP responses across runs ↗](https://pypi.org/project/requests-cache/)

Use a mixin with a Niquests session. The cache reads the body before returning a response, so it removes the scheduling benefit of `multiplexed=True`. For async sessions, start with [niquests-cache](cache.md).

```{.python .record-requests-cache}
import requests_cache
import niquests


class CacheSession(requests_cache.session.CacheMixin, niquests.Session):
    pass


with CacheSession(backend="memory") as session:
    for _ in range(2):
        r = session.get("https://httpbingo.org/uuid")
        print(r.status_code, r.from_cache)
```

## responses

**Patch required** · [Stub HTTP calls in tests ↗](https://pypi.org/project/responses/)

For new tests, [niquests-mock](testing.md) can register routes directly. To keep an existing `responses` suite, load the module aliases in `conftest.py` before importing `responses`. Async tests require an additional adapter.

<details class="extension-example" markdown="1">
<summary>Set up responses for synchronous tests</summary>

```{.python .snippet}
from sys import modules

import requests
import niquests
from niquests.packages import urllib3

# Bind the Requests imports before loading the plugin.
modules["requests"] = niquests
modules["requests.adapters"] = niquests.adapters
modules["requests.models"] = niquests.models
modules["requests.exceptions"] = niquests.exceptions
modules["requests.packages.urllib3"] = urllib3
```

</details>

<details class="extension-example" markdown="1">
<summary>Extend the setup for async tests</summary>

```{.python .snippet}
# Extend the synchronous configuration above.
import typing
from unittest import mock as std_mock  # noqa: E402
import responses  # noqa: E402


class NiquestsMock(responses.RequestsMock):
    """Asynchronous support for responses"""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(
            *args,
            target="niquests.adapters.HTTPAdapter.send",
            **kwargs,
        )

        self._patcher_async = None

    def unbound_on_async_send(self):
        async def send(
            adapter: "niquests.adapters.AsyncHTTPAdapter",
            request: "niquests.PreparedRequest",
            *args: typing.Any,
            **kwargs: typing.Any,
        ) -> "niquests.Response":
            if args:
                # Custom adapters may pass these options positionally.
                try:
                    kwargs["stream"] = args[0]
                    kwargs["timeout"] = args[1]
                    kwargs["verify"] = args[2]
                    kwargs["cert"] = args[3]
                    kwargs["proxies"] = args[4]
                except IndexError:
                    # not all kwargs are required
                    pass

            resp = self._on_request(adapter, request, **kwargs)

            if kwargs.get("stream"):
                return resp

            resp.__class__ = niquests.Response
            return resp

        return send

    def unbound_on_send(self):
        def send(
            adapter: "niquests.adapters.HTTPAdapter",
            request: "niquests.PreparedRequest",
            *args: typing.Any,
            **kwargs: typing.Any,
        ) -> "niquests.Response":
            if args:
                # Custom adapters may pass these options positionally.
                try:
                    kwargs["stream"] = args[0]
                    kwargs["timeout"] = args[1]
                    kwargs["verify"] = args[2]
                    kwargs["cert"] = args[3]
                    kwargs["proxies"] = args[4]
                except IndexError:
                    # not all kwargs are required
                    pass

            return self._on_request(adapter, request, **kwargs)

        return send

    def start(self) -> None:
        if self._patcher:
            # A nested call can reuse the active patchers.
            return

        self._patcher = std_mock.patch(target=self.target, new=self.unbound_on_send())
        self._patcher_async = std_mock.patch(
            target=self.target.replace("HTTPAdapter", "AsyncHTTPAdapter"),
            new=self.unbound_on_async_send()
        )

        self._patcher.start()
        self._patcher_async.start()

    def stop(self, allow_assert: bool = True) -> None:
        if self._patcher:
            # prevent stopping unstarted patchers
            self._patcher.stop()
            self._patcher_async.stop()

            # Create fresh patchers on the next call to start().
            self._patcher = None
            self._patcher_async = None

        if not self.assert_all_requests_are_fired:
            return

        if not allow_assert:
            return

        not_called = [m for m in self.registered() if m.call_count == 0]
        if not_called:
            raise AssertionError(
                "Not all requests have been executed {!r}".format(
                    [(match.method, match.url) for match in not_called]
                )
            )


mock = _default_mock = NiquestsMock(assert_all_requests_are_fired=False)

setattr(responses, "mock", mock)
setattr(responses, "_default_mock", _default_mock)

for kw in [
    "activate",
    "add",
    "_add_from_file",
    "add_callback",
    "add_passthru",
    "assert_call_count",
    "calls",
    "delete",
    "DELETE",
    "get",
    "GET",
    "head",
    "HEAD",
    "options",
    "OPTIONS",
    "patch",
    "PATCH",
    "post",
    "POST",
    "put",
    "PUT",
    "registered",
    "remove",
    "replace",
    "reset",
    "response_callback",
    "start",
    "stop",
    "upsert",
]:
    if not hasattr(responses, kw):
        continue
    setattr(responses, kw, getattr(mock, kw))
```

</details>

## betamax

**Patch required** · [Record and replay HTTP tests ↗](https://pypi.org/project/betamax/)

Betamax imports Requests at startup. Disable its pytest plugin first with `pytest -p no:pytest-betamax`, then install the aliases in `conftest.py` before importing Betamax.

<details class="extension-example" markdown="1">
<summary>Configure Betamax and pytest</summary>

```{.python .snippet}
from sys import modules

import requests
import niquests
from niquests.packages import urllib3

# Bind the Requests imports before loading the plugin.
modules["requests"] = niquests
modules["requests.adapters"] = niquests.adapters
modules["requests.models"] = niquests.models
modules["requests.exceptions"] = niquests.exceptions
modules["requests.packages.urllib3"] = urllib3

# Betamax also imports requests.compat.
modules["requests.compat"] = requests.compat

import betamax

# Niquests closes the response when it finishes reading.
betamax.mock_response.MockHTTPResponse.close = lambda _: None
```

To persist the plugin setting, add this to `pyproject.toml`.

```toml
[tool.pytest.ini_options]
addopts = "-p no:pytest-betamax"
```

</details>

## requests-toolbelt

**Patch required** · [Build multipart bodies and use Requests utilities ↗](https://pypi.org/project/requests-toolbelt/)

Compatibility varies by utility. Code that builds a request body has different requirements from an adapter that imports Requests internals. Check the [upload guide](../guide/uploads.md) before porting a multipart helper. See the [Toolbelt reference](https://toolbelt.readthedocs.io/en/latest/).

## requests-aws4auth

**Direct** · [Sign requests with AWS Signature Version 4 ↗](https://pypi.org/project/requests-aws4auth/)

Pass the signing auth object to `auth=`. See [custom authentication](../guide/custom-auth.md) for how Niquests applies a signer to a prepared request.

## requests-file

**Patch required** · [Read local files through a file adapter ↗](https://pypi.org/project/requests-file/)

The file adapter targets Requests. If you only need to read a local file, use `pathlib.Path` directly. To keep the URL interface, review the [transport adapter contract](../guide/adapters.md).

## requests-mock

**Patch required** · [Register mock routes in pytest ↗](https://pypi.org/project/requests-mock/)

Disable the Requests plugin with `pytest -p no:requests_mock` before loading this fixture. The fixture binds the mock adapter to a Niquests session. For new tests, use [niquests-mock](testing.md).

<details class="extension-example" markdown="1">
<summary>Add the fixture to conftest.py</summary>

```{.python .snippet}
from sys import modules

import pytest

import requests
import niquests
from niquests.packages import urllib3

# Bind Requests imports to Niquests.
modules["requests"] = niquests
modules["requests.adapters"] = niquests.adapters
modules["requests.models"] = niquests.models
modules["requests.exceptions"] = niquests.exceptions
modules["requests.packages.urllib3"] = urllib3
modules["requests.compat"] = requests.compat

@pytest.fixture(scope='function')
def patched_requests_mock():
    """Bind requests-mock to Niquests before creating the mocker."""
    import requests_mock  # noqa: E402

    class _WrappedMocker(requests_mock.Mocker):
        """Adapt the session type and JSON content type."""

        def __init__(self, session=None, **kwargs):
            # we purposely skip invoking super() to avoid the strict typecheck on session.
            self._mock_target = session or niquests.Session
            self.case_sensitive = kwargs.pop('case_sensitive', self.case_sensitive)
            self._adapter = (
                kwargs.pop('adapter', None)
                or requests_mock.adapter.Adapter(case_sensitive=self.case_sensitive)
            )

            self._json_encoder = kwargs.pop('json_encoder', None)
            self.real_http = kwargs.pop('real_http', False)
            self._last_send = None

            if kwargs:
                raise TypeError('Unexpected Arguments: %s' % ', '.join(kwargs))

        def request(self, *args, **kwargs):
            if "response_list" not in kwargs:
                if "headers" not in kwargs:
                    kwargs["headers"] = {}
                if "json" in kwargs and kwargs["json"] is not None:
                    kwargs["headers"]["Content-Type"] = "application/json"
            else:
                for resp in kwargs["response_list"]:
                    if "headers" not in resp:
                        resp["headers"] = {}
                    if "json" in resp and resp["json"] is not None:
                        resp["headers"]["Content-Type"] = "application/json"
            return self.register_uri(*args, **kwargs)

    with _WrappedMocker() as m:
        yield m
```

</details>

```{.python .snippet}
import niquests


def test_response(patched_requests_mock):
    patched_requests_mock.get("https://example.com/", text="hello world")
    assert niquests.get("https://example.com/").text == "hello world"
```

## requests-ntlm

**Direct** · [Authenticate with NTLM ↗](https://pypi.org/project/requests-ntlm/)

Pass the NTLM auth object to `auth=` on a [session](../user/advanced.md) so the handshake can reuse a connection.

## requests-unixsocket

**Patch required** · [Reach a service over a Unix socket ↗](https://pypi.org/project/requests-unixsocket/)

Niquests 3.17.0 introduced [built-in Unix socket support](../guide/unix-sockets.md). Use it to avoid adapting the Requests transport.

## requests-futures

**Unsupported** · [Schedule requests with futures ↗](https://pypi.org/project/requests-futures/)

The futures session targets Requests. With Niquests, [schedule coroutines](../guide/async.md) for async code or [gather lazy responses](../guide/multiplexing.md) in synchronous code.

## requests-kerberos

**Direct** · [Authenticate with Kerberos ↗](https://pypi.org/project/requests-kerberos/)

Pass `HTTPKerberosAuth()` directly to `auth=` in an environment configured for Kerberos.

```{.python .download .local-setup}
import niquests
from requests_kerberos import HTTPKerberosAuth

r = niquests.get("https://intranet.example.org", auth=HTTPKerberosAuth())
print(r.status_code)
```

## requests-pkcs12

**Direct** · [Load a client certificate from a PKCS#12 bundle ↗](https://pypi.org/project/requests-pkcs12/)

Use this package for a PKCS#12 identity. For certificates and keys in PEM format, see [mutual TLS](../guide/mtls.md).

## requests-ntlm3

**Direct** · [Authenticate with NTLM using requests-ntlm3 ↗](https://pypi.org/project/requests-ntlm3/)

Use the authentication handler with a persistent [session](../user/advanced.md) to reuse the authenticated connection.

## requests-gssapi

**Direct** · [Negotiate authentication via GSSAPI ↗](https://pypi.org/project/requests-gssapi/)

Pass the GSSAPI authentication handler to `auth=`. The host must already have the credentials and GSSAPI configuration your service requires.

## requests-oauthlib

**Small change** · [Use OAuth 1 or OAuth 2 sessions ↗](https://pypi.org/project/requests-oauthlib/)

Set `client_id` to your application’s identifier. The historical workaround changes the base class of `OAuth2Session` for the entire process. Check your version of [Requests-OAuthlib](https://requests-oauthlib.readthedocs.io/en/latest/) before using it. The same approach applies to `OAuth1Session`.

```{.python .snippet}
import niquests
from oauthlib.oauth2 import BackendApplicationClient
import requests_oauthlib

requests_oauthlib.OAuth2Session.__bases__ = (niquests.Session,)

client = BackendApplicationClient(client_id=client_id)
session = requests_oauthlib.OAuth2Session(client=client)
```

## vcrpy

**Direct** · [Record and replay cassettes for sync tests ↗](https://pypi.org/project/vcrpy/)

VCR.py records synchronous calls at the connection pool. The direct compatibility rating applies to synchronous sessions. For ordinary buffered requests with `AsyncSession`, the pytest fixture below records the entire body and returns a fresh reader. Use a local test server for streaming or multiplexing.

```{.python .record-cassette}
from pathlib import Path
from tempfile import TemporaryDirectory
import niquests
import vcr

with TemporaryDirectory() as directory:
    path = str(Path(directory) / "cassette.yaml")
    with vcr.use_cassette(path) as tape:
        first = niquests.get("https://httpbingo.org/uuid")
        print("Recorded", len(tape))
    with vcr.use_cassette(path, record_mode="none") as tape:
        second = niquests.get("https://httpbingo.org/uuid")
        print("Replayed", tape.play_count, first.json() == second.json())
```

For the async test, install the test dependencies alongside Niquests.

```sh
python -m pip install vcrpy pytest pytest-asyncio
```

<details class="extension-example" markdown="1">
<summary>Add the async cassette fixture to conftest.py</summary>

```{.python .snippet}
import functools
import itertools
import logging
from io import BytesIO
from unittest import mock

import pytest
from niquests.packages.urllib3 import AsyncHTTPConnectionPool, AsyncHTTPResponse, HTTPHeaderDict
from vcr.errors import CannotOverwriteExistingCassetteException
from vcr.patch import CassettePatcherBuilder
from vcr.request import Request

log = logging.getLogger(__name__)

_original_async_urlopen = AsyncHTTPConnectionPool.urlopen
_original_build = CassettePatcherBuilder.build

_DEFAULT_PORTS = {"https": 443, "http": 80}


def _serialize_headers(headers) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for key, val in headers.items():
        out.setdefault(key, []).append(val)
    return out


def _deserialize_headers(headers: dict[str, list[str]]) -> HTTPHeaderDict:
    hd = HTTPHeaderDict()
    for key, values in headers.items():
        if isinstance(values, list):
            for v in values:
                hd.add(key, v)
        else:
            hd.add(key, values)
    return hd


def _reconstruct_uri(pool, url: str) -> str:
    if url.startswith(("http://", "https://")):
        return url
    scheme = pool.scheme or "http"
    host = pool.host
    port = pool.port
    port_postfix = f":{port}" if port and port != _DEFAULT_PORTS.get(scheme) else ""
    return f"{scheme}://{host}{port_postfix}{url}"


def _build_async_response(vcr_response) -> AsyncHTTPResponse:
    headers = dict(vcr_response.get("headers", {}))
    for k in [h for h in headers if h.lower() == "transfer-encoding"]:
        del headers[k]
    body = vcr_response.get("body", {}).get("string", b"")
    if isinstance(body, str):
        body = body.encode("utf-8")
    return AsyncHTTPResponse(
        body=BytesIO(body),
        status=vcr_response["status"]["code"],
        reason=vcr_response["status"]["message"],
        headers=_deserialize_headers(headers),
        preload_content=False,
        decode_content=False,
    )


def _make_async_urlopen(cassette):
    @functools.wraps(_original_async_urlopen)
    async def vcr_async_urlopen(self, method, url, body=None, headers=None, **kw):
        if headers is None:
            headers = {}
        uri = _reconstruct_uri(self, url)
        vcr_request = Request(method, uri, body, _serialize_headers(headers))

        if cassette.can_play_response_for(vcr_request):
            log.info("Playing response for %s from cassette", vcr_request)
            return _build_async_response(cassette.play_response(vcr_request))

        if cassette.write_protected and cassette.filter_request(vcr_request):
            raise CannotOverwriteExistingCassetteException(
                cassette=cassette, failed_request=vcr_request,
            )

        log.info("%s not in cassette, sending to real server", vcr_request)
        response = await _original_async_urlopen(
            self, method, url, body=body, headers=headers, **kw
        )
        # Keep the encoded bytes consistent with the recorded headers.
        recorded = {
            "status": {"code": response.status, "message": response.reason or ""},
            "headers": _serialize_headers(response.headers),
            "body": {"string": await response.read(decode_content=False)},
        }
        cassette.append(vcr_request, recorded)
        return _build_async_response(recorded)

    return vcr_async_urlopen


def _patched_build(self):
    return itertools.chain(
        _original_build(self),
        (mock.patch.object(
            AsyncHTTPConnectionPool, "urlopen",
            _make_async_urlopen(self._cassette),
        ),),
    )


@pytest.fixture(scope="session", autouse=True)
def _vcr_async_urllib3():
    """Monkey-patch vcrpy so cassettes also cover async urllib3."""
    CassettePatcherBuilder.build = _patched_build
    yield
    CassettePatcherBuilder.build = _original_build
```

</details>

With the fixture in `conftest.py`, save this test as `test_cassette.py`.
Run `python -m pytest test_cassette.py` twice, once to record the request
and once to replay it. The `pytest-asyncio` plugin runs the event loop.

```{.python .snippet}
import niquests
import pytest
import vcr


@pytest.mark.asyncio
@vcr.use_cassette("async.yaml")
async def test_async_request():
    async with niquests.AsyncSession() as s:
        r = await s.get("https://httpbingo.org/get")
        assert r.status_code == 200
        assert r.json()["url"] == "https://httpbingo.org/get"
```
