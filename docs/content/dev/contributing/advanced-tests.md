# Advanced testing

Choose the environment that owns the behavior. A browser controls DNS and TLS, while native Python can configure both. A successful test in one environment cannot establish behavior in the other.

## Local protocol and revocation tests

For an HTTP/2 or HTTP/3 test, run Docker Compose and make sure the [local stack](https://github.com/jawah/niquests/blob/main/docker-compose.yaml) can bind TCP ports 8888, 4443, 9999 and 8754. QUIC also needs UDP on port 4443. Windows uses [its own Compose file](https://github.com/jawah/niquests/blob/main/docker-compose.win.yaml).

```sh
nox -s test-3.12 -- tests/test_multiplexed.py
```

Nox prepares certificates, starts Traefik and go-httpbin, checks readiness and stops its services after the run. The fixtures route test hostnames to the local stack and supply the test CA. If Docker runs in a VM, see [the fixture networking notes](https://github.com/jawah/niquests/blob/main/tests/revocation/README.md).

For an IDE, use [the managed server](running-tests.md#debug-in-your-ide). The Docker-only variant `nox -s local_server -- --no-revocation` returns immediately. Stop it yourself with `docker compose stop`, or `docker compose -f docker-compose.win.yaml stop` on Windows.

### Verify certificate status

```sh
nox -s revocation
```

This Python 3.12 session requires the stack to be available. It generates a fresh test PKI, starts local responders on ports 8890 and 8891 and runs fixture smoke tests plus synchronous and asynchronous OCSP and CRL checks. The generator and OCSP responder use `cryptography` and need no OpenSSL executable.

The regular suite includes the integration tests. It skips collecting the fixture smoke tests by default. To check the fixture itself in an [editable environment](running-tests.md#debug-in-your-ide) without Docker, explicitly select its file.

```sh
python -m pytest -q tests/test_revocation_fixtures.py
```

## Transport compatibility

Use Python 3.11. The cohabitation session runs twice in one environment, first with urllib3-future in its separate namespace and then with upstream urllib3 and Requests installed alongside it. Start fresh so the second installation cannot affect the first run.

```sh
nox -s test_cohabitation
```

The transport session runs two focused checks. One installs the minimum supported transport used by the test. The other selects the uTLS backend and verifies that the backend is active.

```sh
nox -s test_transport
```

## Pyodide

Use Python 3.13 and the selected runtime. The [CI setup](https://github.com/jawah/niquests/blob/main/.github/workflows/run-tests.yml) shows how the runners install Node.js, Chrome with ChromeDriver and Firefox. Start with one target.

```sh
nox -s "emscripten(node)"
```

For browser-specific behavior run `nox -s "emscripten(chrome)"` or `nox -s "emscripten(firefox)"`. These sessions download Pyodide, rebuild the local wheel and run [`tests/test_emscripten.py`](https://github.com/jawah/niquests/blob/main/tests/test_emscripten.py). Save any artifacts you need from `dist/` first. The session replaces that directory. Use Docker Compose for the local protocol cases.

## WASI components

Use Python 3.13 with Wasmtime on Linux, as in CI. The session downloads build inputs, builds components and runs them under the host. It exercises WASI HTTP and socket transports, with the guest sources in [`tests/wasi_guest/`](https://github.com/jawah/niquests/tree/main/tests/wasi_guest).

```sh
nox -s wasi
```

When reporting a failure, include the component profile, host version and whether the failing case used HTTP interfaces or sockets. [Read about WASI transports](../../guide/wasi.md).
