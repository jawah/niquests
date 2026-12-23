# Writing tests

Start with the behavior a caller can observe. If a redirect loses part of an upload, compare the bytes received by the second endpoint with the original payload. A check that a rewind helper was called would miss a rewind to the wrong offset.

## Choose a fixture

Prefer a real exchange using an existing fixture. Add the test next to related cases and follow the module's parametrization style. [Find the implementation and test module](../../tools/architecture.md#code-map) or inspect [`tests/conftest.py`](https://github.com/jawah/niquests/blob/main/tests/conftest.py).

| What you need to observe | Start here |
| --- | --- |
| Headers, cookies, request bodies or redirects | `httpbin` gives you a callable such as `httpbin("headers")`. Use `httpbin_secure` for its TLS endpoint. |
| Exact wire bytes, a partial response or a disconnect | [`tests/testserver/server.py`](https://github.com/jawah/niquests/blob/main/tests/testserver/server.py) serves a local socket. See [`test_lowlevel.py`](https://github.com/jawah/niquests/blob/main/tests/test_lowlevel.py). |
| Negotiated protocol, multiplexing or WebSockets | `local_httpbin`, `traefik_resolver` and `traefik_ca_bundle` connect to the [local stack](advanced-tests.md#local-protocol-and-revocation-tests). |
| Application behavior without a network | Pass the app to the session. See the [WSGI and ASGI examples](../../guide/testing.md). |
| Certificate status and cache reuse | `revocation_requests` records calls to the local responders. See [`test_ocsp.py`](https://github.com/jawah/niquests/blob/main/tests/test_ocsp.py). |
| A pure transformation | Use the real object and compare its return value and state. No server is needed to test a header mapping. |

## Check the failure first

1. Reproduce the issue on the unmodified checkout. A missing dependency, skipped case or unrelated connection error tells you little about the bug.
2. Assert the smallest observable difference. For stateful bugs, make a second request with the same object. See [the hook regression](first-change.md).
3. Make the fix and rerun the same node ID. Run the containing module to catch effects on nearby behavior.
4. If the behavior is shared, cover both `Session` and `AsyncSession`. Exercise `stream=True` when body consumption or cleanup matters. For a multiplexed request, resolve the response before checking the result.

A useful cleanup test sets `pool_maxsize=1` and makes a follow-up request after an error. [`test_response_hook_type_error`](https://github.com/jawah/niquests/blob/main/tests/test_hooks.py) checks the exception, the closed response and whether the same session can make progress.

## Keep compatibility visible

Distinguish a regression from an intentional Requests behavior. When changing a public default, include an example showing existing behavior and explain the impact on callers. For a transport issue, isolate the exchange in urllib3-future before deciding which repository needs a patch.

## Understand the coverage check

The [CI workflow](https://github.com/jawah/niquests/blob/main/.github/workflows/run-tests.yml) combines statement coverage across operating systems, Python versions, runtimes and transport configurations. The combined report must reach **100%**. A local run on one interpreter can legitimately miss Windows or WebAssembly paths.

Nox writes parallel coverage files. In an environment with `coverage` installed, inspect a local run with the following commands. `--keep` preserves the individual inputs.

```sh
python -m coverage combine --keep
python -m coverage report --show-missing
```

Check the matching lines in your working tree. A missing line may have moved after a change. Prefer an end-to-end case that exercises the branch naturally. The existing `# Defensive:` exclusion in [`.coveragerc`](https://github.com/jawah/niquests/blob/main/.coveragerc) is for genuinely impractical safeguards. Explain the specific condition in the comment and the review.

[Build a test command](running-tests.md) · [Submit a change](pull-requests.md)
