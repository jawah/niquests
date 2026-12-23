"""Generate the tool reference material and downloadable examples from local sources."""

from __future__ import annotations

import inspect
import re
import textwrap
import zipfile
from urllib.parse import urljoin

import niquests.exceptions as errors

# Former Zensical pages still have a directory index for bookmarked URLs.
DIRECTORY_REDIRECTS = {
    "cookbook/etag": ("cookbook/cache", ""),
    "dev/httpx": ("dev/migrate", "#httpx"),
    "tools/tls": ("tools/session", ""),
    "tools/protocols": ("tools/session", ""),
}


def canonical_pages(site):
    aliases = {site / route / "index.html" for route in DIRECTORY_REDIRECTS}
    return sorted(set(site.rglob("index.html")) - aliases)


def export_markdown(path, source, base):
    """Keep copied pages and llms-full.txt usable outside the Zensical renderer."""
    source = re.sub(r"\A---\n.*?\n---\n", "", source, flags=re.S)
    if path.parts[0] == "api":
        # Signatures already contain types and defaults. Keep the notes under each signature.
        source = re.sub(
            r'<details class="api-parameters".*?<div class="param-head">.*?</div>', "**Parameters**", source, flags=re.S
        )
        source = re.sub(r'^<details class="api-param".*\n<summary><code>(.*?)</code>.*\n\n', r"- `\1` — ", source, flags=re.M)
        source = re.sub(r'^<div class="api-param"><code>(.*?)</code>.*</div>', r"- `\1`", source, flags=re.M)
        source = re.sub(r'^<p class="param-type">.*</p>\n|^</details>\n?', "", source, flags=re.M)
    source = re.sub(r'<div class="migration-tools">.*?</div>', "", source, flags=re.S)
    # A tab is a label followed by an indented block. Dedent the block as a unit,
    # preserving indentation inside Python functions and context managers.
    source = re.sub(
        r'^=== "([^"]+)"\n((?:(?:    [^\n]*)?\n)+)',
        lambda m: f"**{m[1]}**\n" + textwrap.dedent(m[2]),
        source + "\n",
        flags=re.M,
    )
    source = re.sub(r"^( *)```\{\.python[^}]*\}", r"\1```python", source, flags=re.M)

    # Resolve links outside fenced code only. Assets sit alongside the markdown/ tree.
    def link(match):
        href = match[1]
        origin = base + ("markdown/" if href.split("#")[0].split("?")[0].endswith(".md") else "") + path.as_posix()
        return "](" + urljoin(origin, href) + ")"

    parts = re.split(r"(^[ \t]*```[^\n]*\n.*?^[ \t]*```[ \t]*$)", source, flags=re.M | re.S)
    for i in range(0, len(parts), 2):
        text = re.sub(r"^</?(?:section|div)\b[^>]*>(?:</div>)?$", "", parts[i], flags=re.M)
        text = re.sub(r"\)\{ [^{}\n]*\}", ")", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        parts[i] = re.sub(r"\]\((?!#|https?://|mailto:)([^)\s]+)\)", link, text)
    return "".join(parts).strip() + "\n"


# The source map and Nox command picker share the same entry points.
# The key names the test module, excluding test_ and .py.
TEST_AREAS = {
    "hooks": ("Lifecycle hooks", "hooks.py"),
    "requests": ("Sessions and redirects", "sessions.py"),
    "async": ("Async sessions", "async_session.py"),
    "iter_lines": ("Streaming lines", "models.py"),
    "structures": ("Headers and mappings", "structures.py"),
    "rate_limiters": ("Rate limiting", "hooks.py"),
    "multiplexed": ("Multiplexing", "adapters.py"),
    "websocket": ("WebSockets", "adapters.py"),
    "sse": ("Server-sent events", "adapters.py"),
    "lowlevel": ("Low-level transport", "adapters.py"),
    "wsgi": ("WSGI", "extensions/sgi/__init__.py"),
    "asgi": ("ASGI", "extensions/sgi/_async/__init__.py"),
    "unixsocket": ("Unix sockets", "extensions/unixsocket/__init__.py"),
    "ocsp": ("OCSP", "extensions/revocation/_ocsp/__init__.py"),
    "crl": ("CRL", "extensions/revocation/_crl/__init__.py"),
    "emscripten": ("Pyodide", "extensions/pyodide/__init__.py"),
    "wasi_async_components": ("WASI components", "extensions/wasi/_adapter.py"),
}


def code_map(root, repo):
    rows = []
    for key, (title, module) in TEST_AREAS.items():
        test = f"test_{key}.py"
        src = f"src/niquests/{module}"
        for path in (src, f"tests/{test}"):
            if not (root / path).is_file():
                raise ValueError(f"Missing contributor link target {path}")
        rows.append(
            f"- [{title}](../dev/contributing/running-tests.md?target={key}) "
            f"[`{module}`]({repo}/blob/main/{src}) "
            f"[`{test}`]({repo}/blob/main/tests/{test})"
        )
    return '<div class="code-map" markdown="1">\n\n' + "\n".join(rows) + "\n\n</div>"


# Each entry pairs a recovery step with the guide that explains it.
ADVICE = {
    "RequestException": (
        "Catch specific subclasses first. Check the original cause and the attached request or response before retrying.",
        "errors",
    ),
    "HTTPError": (
        "Check exc.response.status_code and handle expected unsuccessful status codes explicitly.",
        "responses",
    ),
    "InvalidJSONError": ("Check the outgoing JSON for unsupported values and non-finite numbers before sending it.", "bodies"),
    "JSONDecodeError": (
        "Check the status and Content-Type before decoding. A successful response may have an empty body.",
        "responses",
    ),
    "ConnectionError": ("Check the hostname, network and proxy settings. Look at __cause__ for the transport error.", "dns"),
    "ProxyError": (
        "Check the proxy URL and whether this host should use the proxy. Review HTTP_PROXY, HTTPS_PROXY and NO_PROXY.",
        "proxies",
    ),
    "SSLError": (
        "Check the server name, certificate chain and local CA store. Supply the correct CA bundle for a private authority.",
        "certificates",
    ),
    "Timeout": ("Use separate connect and read limits. Check which timeout subclass was raised.", "errors"),
    "ConnectTimeout": (
        "Connection setup exceeded its limit. Check reachability and the connect timeout before a bounded retry.",
        "errors",
    ),
    "ReadTimeout": (
        "The server took too long between reads. It may already have processed the request. Check before repeating a write.",
        "errors",
    ),
    "URLRequired": ("Pass a complete URL or configure a base URL on the session.", "adapters"),
    "TooManyRedirects": (
        "Inspect the redirect destinations with automatic redirects disabled. Look for an unexpected cycle.",
        "redirects",
    ),
    "MissingSchema": ("Include a scheme such as https:// or set a base URL on your session.", "adapters"),
    "InvalidSchema": ("Check the URL scheme and the installed extras. Custom schemes need a matching adapter.", "adapters"),
    "InvalidURL": ("Check the hostname, port and URL encoding. Pass query values via params.", "adapters"),
    "InvalidHeader": ("Use strings or bytes for header values and remove unintended whitespace or line breaks.", "headers"),
    "InvalidProxyURL": ("Check that the configured proxy URL has a scheme, hostname and valid port.", "proxies"),
    "ChunkedEncodingError": (
        "A transfer ended early or framing was invalid. Discard incomplete data and check the server logs before retrying.",
        "streaming",
    ),
    "ContentDecodingError": (
        "Check that the advertised content encoding matches the received body. Inspect the server or intermediary.",
        "responses",
    ),
    "StreamConsumedError": ("Read the stream only once. Buffer it first if several consumers need the same data.", "streaming"),
    "RetryError": ("The configured retry policy ran out of attempts. Inspect the transport error and server status.", "errors"),
    "UnrewindableBodyError": (
        "A redirect or retry required replaying the upload. Reopen the body or use a seekable file.",
        "uploads",
    ),
    "MultiplexingError": (
        "Resolve responses through the session that sent them. Keep that session open through gather().",
        "multiplexing",
    ),
}


def exceptions(anchors):
    rows = []
    for name, cls in inspect.getmembers(errors, inspect.isclass):
        if cls.__module__ != errors.__name__ or not issubclass(cls, errors.RequestException):
            continue
        advice, guide = ADVICE[name]
        parents = [base.__name__ for base in cls.__bases__ if issubclass(base, errors.RequestException)]
        bases = " and ".join(f"[`{base}`](#{base})" for base in parents) or "`OSError`"
        key = next(key for key in anchors if key.endswith("." + name))
        href = anchors[key].replace("#", ".md#")
        rows.append(
            f'<section class="error-entry" markdown="1">\n\n## {name} {{ #{name} }}\n\n'
            f"Inherits from {bases}.\n\n{advice}\n\n"
            f"[API references](../{href}) · [Related guide](../guide/{guide}.md)\n\n</section>"
        )
    return (
        """---
template: interactive.html
tool: exceptions
hide: [toc]
---

# HTTP exception navigator

Find an exception by name or paste a sanitized Python traceback. Matching happens in this tab.
The last recognized Niquests exception takes priority. A transport cause with the same short name may have a different type.

<div id="workbench"></div>

### Catch a specific failure

Use the narrowest handler that matches the recovery step. This example handles a connection timeout
separately from a server that stopped responding.

```{.python .play}
import niquests
from niquests.exceptions import ConnectTimeout, ReadTimeout

try:
    r = niquests.get("https://httpbingo.org/get", timeout=(3, 10))
    r.raise_for_status()
    print(r.status_code)
except ConnectTimeout:
    print("Could not establish a connection in time")
except ReadTimeout:
    print("The server did not respond in time")
```

"""
        + "\n\n".join(rows)
        + "\n"
    )


def cookbook(root, site_url):
    """Package the exact same examples and filenames offered by the recipe pages."""
    folder = root / "cookbook"
    index = (folder / "index.md").read_text()
    recipes = re.findall(r"\]\(([\w-]+)\.md\)", index)
    assert sorted(recipes) == sorted(p.stem for p in folder.glob("*.md") if p.stem != "index")
    fence = re.compile(r"^( *)```\{\.python \.(?:play|record-[\w-]+)\}\n(.*?)^\1```$", re.M | re.S)
    readme = [
        "# Niquests examples",
        "Use a fresh Python 3.12 environment. Install the dependencies with `python -m pip install -r requirements.txt`.",
        "Run each script without arguments. Open the linked examples for expected output. "
        "For example, `python fastapi-test.py` runs without network access. The chat example includes a local event stream.",
    ]
    with zipfile.ZipFile(root / "niquests-cookbook.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        contents = ["# Examples", "[Installation and scripts](README.md)"]
        for slug in recipes:
            source = (folder / f"{slug}.md").read_text()
            title = source.splitlines()[0].removeprefix("# ").split(" {")[0]
            files = []
            paired = '=== "Async"' in source

            def script(match):
                _, code = match.groups()
                i = len(files)
                filename = slug + ("_async" if i else "") + ".py"
                code = textwrap.dedent(code).rstrip() + "\n"
                compile(code, filename, "exec")
                archive.writestr(filename, code)
                files.append(f"`{filename}`")
                return f"[{filename}](../{filename})\n\n```python\n{code}```"

            # A Markdown reader outside Zensical needs ordinary headings, links and code fences.
            source = fence.sub(script, source)
            source = re.sub(r'^=== "(\w+)"', r"## \1", source, flags=re.M)
            source = re.sub(r" \{ #[\w-]+\}", "", source)
            source = re.sub(r"\]\(\.\./([\w/-]+)\.md", rf"]({site_url}\1/", source)
            assert len(files) == (2 if paired else 1), slug
            archive.writestr(f"cookbook/{slug}.md", source)
            contents.append(f"- [{title}](cookbook/{slug}.md)")
            readme.append(f"- [{title}](cookbook/{slug}.md) — {', '.join(files)}")
        archive.writestr("README.md", "\n\n".join(readme) + "\n")
        archive.writestr("cookbook.md", "\n\n".join(contents) + "\n")
        archive.writestr(
            "requirements.txt",
            "niquests[ws,rtls,utls]>=3.21.6\nurllib3-future>=2.22.900,<3\n"
            "fastapi>=0.166.0\nflask\npytest\ntqdm\ntrustme\nniquests-cache>=0.2.4,<1\n",
        )


def echo(source):
    """Use the guide's async example on the home page, including browsers without JSPI."""
    guide = (source / "guide/websockets.md").read_text()
    block = guide.split("```{.python .play .home-echo}\n")[1].split("```")[0]
    return textwrap.dedent(block).rstrip()
