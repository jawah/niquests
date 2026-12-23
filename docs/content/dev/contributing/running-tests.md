---
template: interactive.html
tool: tests
---

# Running tests

Choose a feature, run the full suite on one interpreter or select a specialist environment. Copy the command into a terminal at the root of [your checkout](../contributing.md#new-contributors). Nox installs the dependencies for that session.

<div id="workbench"></div>

<div class="test-preview" markdown="1">

```sh
nox -s test-3.12 -- tests/test_hooks.py
```

</div>

## Run one test

Everything after `--` in a native `test-*` session goes to pytest. Use a node ID for a single regression, or pass `-k` to select related names in a module.

```sh
nox -s test-3.12 -- tests/test_hooks.py::test_combined_lifecycle_hooks
```

```sh
nox -r -s test-3.12 -- tests/test_hooks.py -k lifecycle
```

`-r` reuses the Nox environment and still runs the install steps. This matters when you edit the library, because the session installs Niquests from the checkout. Drop `-r` to start fresh after a dependency change.

## Run the suite

```sh
nox -s test-3.12
```

Read the skip summary as well as the pass count. Nox tries to start a local Docker Compose stack. Outside CI, an unavailable stack can leave protocol tests skipped. Some live tests also need an internet connection. If you changed networking code, confirm that the relevant test actually ran.

Use `nox --list` to see other interpreters. Python 3.12 exercises the MeteorJSON speedup. Run another native session, for example `nox -s test-3.11`, to check the standard library JSON path.

## Debug in your IDE

For quick iterations, install the development dependencies into a separate virtual environment and point the IDE at its interpreter. The requirements file installs the checkout in editable mode. Include the WebSocket extra for WebSocket tests.

```sh
python -m pip install -r requirements-dev.txt -e ".[socks,ws]"
python -m pytest -q tests/test_hooks.py
```

For cases using `local_httpbin`, start the services in another terminal with Python 3.13 and Docker Compose available.

```sh
nox -s local_server
```

Wait for the readiness message, run pytest directly in your IDE and stop the server with Ctrl-C when finished. Regular Nox test sessions manage their own services. Stop the standalone server before switching back to Nox.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Nox cannot find a Python interpreter | Install the selected interpreter or choose one you have from `nox --list`. |
| A protocol test skips | Read the reason with `-rs`. Check `docker compose version`, the running daemon and `TRAEFIK_HTTPBIN_ENABLE`. |
| Port 8890 or 8891 is busy | A revocation server may already be running. Stop your previous `local_server` session. |
| Your edit has no effect | Run `python -c "import niquests; print(niquests.__file__)"` in the IDE environment and check which checkout it loads. |
| No tests were collected | Run `python -m pytest --collect-only -q tests/test_hooks.py` in the editable environment and copy the node ID. |

[Choose a fixture](writing-tests.md) · [Run advanced tests](advanced-tests.md) · [Find the implementation](../../tools/architecture.md#code-map)
