# Submitting a change

Aim for a patch a reviewer can reproduce in one checkout. For a bug fix, the most useful opening sentence often describes the exact request that used to fail.

## Steps for submitting code

1. [Fork and clone Niquests](../contributing.md#new-contributors). Start your branch from an up-to-date `main`.
2. Run the relevant tests before editing. Add a [regression test](writing-tests.md) and check that it fails for the expected reason.
3. Make the smallest change that addresses the cause. Run the failing case again, then its module and the appropriate [test sessions](running-tests.md).
4. Describe user-visible changes in [`HISTORY.md`](https://github.com/jawah/niquests/blob/main/HISTORY.md) under **Unreleased**. Include a short example in the guide if the way a caller uses Niquests changes.
5. Review your diff and open a pull request against `jawah/niquests:main`. Link the issue if there is one.

## Code style

Follow the surrounding code. Keep unrelated refactors and formatting changes separate. The [pre-commit configuration](https://github.com/jawah/niquests/blob/main/.pre-commit-config.yaml) runs Ruff, mypy and other repository checks through Nox.

```sh
nox -s lint
git status --short
git diff --check
```

Some hooks edit files. Review their changes and rerun the checks. For documentation changes run `nox -s docs` as well. If you changed the site interface, [check it in Chromium](documentation.md#check-the-rendered-site).

## Write the commit and pull request

Recent commits use short subjects such as `fix: preserve lifecycle hooks when combining them`, `test: combine coverage from cohabitation and transport runs` and `docs: write changelog for 3.21.6`. Use the prefix that describes the change.

A reviewer should be able to answer three questions from the description.

- What did the caller do, and what went wrong?
- Why does this change fix that behavior? Mention implications for sync, async and Requests compatibility where relevant.
- Which commands did you run, and which environments still need CI?

For the [lifecycle hook example](first-change.md), the key detail is that combining hooks unexpectedly changed a later request. The test reuses the first hook and checks the header received by the server.

## Contribution suitability

Discuss changes to public defaults or large features early. Include the use case, any relevant standard and an example API. Maintainers weigh compatibility, maintenance cost and how the behavior fits both clients.

## Code review

Maintainers review changes before merging. Answer feedback with examples, tests or a smaller diff. If you disagree with a suggestion, explain the tradeoff and show the behavior you want to preserve. Keep the discussion [cordial](../contributing.md#be-cordial).
