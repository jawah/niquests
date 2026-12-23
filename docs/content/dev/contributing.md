# Contribute to Niquests { #contributors-guide }

A failing test, a clearer example or a small fix makes a good first contribution. If you already have a bug in mind, [find the implementation and its tests](../tools/architecture.md#code-map).

- [Walk through a real fix](contributing/first-change.md){ data-icon="git-pull-request" }
  See how two HTTP requests exposed a bug in lifecycle hooks.
- [Run tests](contributing/running-tests.md){ data-icon="flask-conical" }
  Choose a feature and Python version to get a Nox command.
- [Improve a guide](contributing/documentation.md){ data-icon="file-code" }
  Preview the site, add a live example or record a native session.
- [Report an issue](contributing/reporting-issues.md){ data-icon="circle-alert" }
  Share a reproducer or propose a change to the Python API.

For a potential security issue, [contact the maintainers privately](../community/vulnerabilities.md).

## Set up your checkout { #new-contributors }

Start with Git and Python 3.12. This version can run both the native tests and the documentation build. [Fork Niquests](https://github.com/jawah/niquests/fork), then replace `YOUR-USERNAME` with your GitHub username.

```sh
git clone https://github.com/YOUR-USERNAME/niquests.git
cd niquests
git switch -c my-first-change
```

Install Nox in a virtual environment. It creates a separate environment for each test session.

=== "macOS / Linux"

    ```sh
    python3.12 -m venv .venv
    source .venv/bin/activate
    python -m pip install nox
    nox --list
    ```

=== "PowerShell"

    ```sh
    py -3.12 -m venv .venv
    .\.venv\Scripts\Activate.ps1
    python -m pip install nox
    nox --list
    ```

## Run your first test { #code-contributions }

Try a real HTTP exchange on your own machine. This test uses pytest's HTTPBin server. The command skips the separate Docker stack just for this run.

=== "macOS / Linux"

    ```sh
    TRAEFIK_HTTPBIN_ENABLE=false nox -s test-3.12 -- tests/test_hooks.py::test_combined_lifecycle_hooks
    ```

=== "PowerShell"

    ```sh
    cmd.exe /d /c "set TRAEFIK_HTTPBIN_ENABLE=false&& nox -s test-3.12 -- tests/test_hooks.py::test_combined_lifecycle_hooks"
    ```

The first run installs dependencies. Look for `1 passed` and a successful Nox session. [Follow the two requests](contributing/first-change.md) to see why the second one matters.

## Ask for early feedback { #get-early-feedback }

For a new API or a change to Requests compatibility, [open a feature request](contributing/reporting-issues.md#feature-requests) with a short example before investing in a large patch. A draft pull request is useful when you already have a failing test.

## Be cordial

**Be cordial or be on your way.** — [Kenneth Reitz](https://kennethreitz.org/essays/2013/be_cordial_or_be_on_your_way)

Treat other contributors with respect, including when you disagree. Read the [code of conduct](https://github.com/jawah/niquests/blob/main/.github/CODE_OF_CONDUCT.md) and meet the [maintainers](authors.md).
