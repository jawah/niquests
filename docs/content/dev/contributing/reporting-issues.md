# Reporting issues

For help using the client, start with [Support](../../community/support.md). If the issue could affect security, use the [private reporting process](../../community/vulnerabilities.md) before sharing any details publicly.

## Bug reports

[Search existing issues](https://github.com/jawah/niquests/issues?q=is%3Aissue) including closed ones. If the behavior is new, [open a bug report](https://github.com/jawah/niquests/issues/new?template=Bug_report.md).

- Provide the smallest example that still fails, including imports and any relevant session options. Replace private addresses and credentials with safe sample values.
- Describe the expected result and the actual result. Include the complete sanitized traceback for an exception.
- Say whether you used `Session` or `AsyncSession`, whether the request streamed or multiplexed, and whether it happens on a fresh session or only after reuse.
- Include the installation method and the output of the following command from the environment that reproduces the issue.

```sh
python -m niquests.help
```

For an intermittent problem, include how often it happens. If the negotiated protocol matters, include `response.http_version` when a response is available. The [exception navigator](../../tools/exceptions.md) can help identify the exception class.

## Feature requests

[Propose a feature](https://github.com/jawah/niquests/issues/new?template=Feature_request.md) with the problem you are solving, who needs it and what you have tried. Show how you would write the call in Python. If the proposal comes from a standard, link the relevant section.

For a new session option, describe its default and what callers should observe when they enable it. Consider how the same option would behave in the other client and in runtimes where the host controls networking.
