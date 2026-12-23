---
template: interactive.html
tool: curl
hide: [toc]
---

# Convert cURL to Python

Paste a single cURL command to generate Niquests code. Choose sync or async Python, a reusable session and streamed downloads. Conversion happens locally. The converter never runs the command.

<div id="workbench"></div>

## Convert a JSON POST

Start with a public example. Single quotes keep the JSON together in a POSIX shell.

```sh
curl -H 'Content-Type: application/json' -d '{"city":"Paris"}' https://httpbingo.org/post
```

The corresponding Python request uses `json=` to serialize the object and set the content type.

```{.python .play}
import asyncio
import niquests


async def main():
    r = await niquests.apost("https://httpbingo.org/post", json={"city": "Paris"})
    r.raise_for_status()
    print(r.json()["json"])


asyncio.run(main())
```

## What the converter accepts

- A single HTTP or HTTPS URL, `-X`, `-H`, `-A`, `-b` and `-u`.
- `-d`, `--data-raw`, `--json` and `-F` for fields or local file paths. Files are opened by the generated Python script.
- `-L`, `-I` and `--max-time`. A Python timeout applies to connection and read waits. It does not impose cURL’s total time limit.
- Single and double quotes and backslash line continuations. Shell pipelines, commands and variable expansion are unsupported.

Use sample data. Sensitive header values, credentials, query values and common secret fields are replaced by default. Review paths, filenames and payloads before copying code. Redaction cannot recognize every private value.

[Send request bodies](../guide/bodies.md) · [Upload files](../guide/uploads.md) · [Move from Requests](../dev/migrate.md#requests)
