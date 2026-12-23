# Contributing to Niquests

Start with the [Niquests contributor guide](https://niquests.readthedocs.io/en/latest/dev/contributing/). It covers setup, a real regression and how to get a patch reviewed.

## Find the right place

- **Security issues** go through the [private reporting process](../SECURITY.md).
- **Usage questions** can start with [Support](https://niquests.readthedocs.io/en/latest/community/support/).
- **Bugs and feature requests** belong in [GitHub Issues](https://github.com/jawah/niquests/issues). Search closed reports too. Include a minimal example, the expected and actual results and, for bugs, sanitized output from `python -m niquests.help`.

## Prepare a pull request

Fork the repository and work on a branch based on `main`. Discuss changes to public behavior early.

1. [Find the implementation and tests](https://niquests.readthedocs.io/en/latest/tools/architecture/#code-map). Reproduce the failure with an existing fixture where possible.
2. Keep the patch focused. Consider both synchronous and asynchronous clients and compatibility with Requests.
3. [Build a test command](https://niquests.readthedocs.io/en/latest/dev/contributing/running-tests/) and run the relevant checks. For example, with Python 3.12 and Nox installed, `nox -s test-3.12 -- tests/test_hooks.py` runs the hook tests. Run `nox -s lint` for code changes and `nox -s docs` for documentation.
4. Open a pull request against `jawah/niquests:main`. Describe what changed and how you verified it.

See [Submitting a change](https://niquests.readthedocs.io/en/latest/dev/contributing/pull-requests/) and the [code of conduct](CODE_OF_CONDUCT.md).
