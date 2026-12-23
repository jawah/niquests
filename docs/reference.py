"""Generate browsable and machine-readable reference pages from the public API."""

from __future__ import annotations

import ast
import importlib
import inspect
import json
import re
import textwrap
import zlib
from enum import Enum
from html import escape
from pathlib import Path

import niquests

# Keep the public names even when they are re-exports from a different module.
GROUPS = {
    "functions": (
        "Request functions",
        "request arequest get aget options aoptions head ahead post apost put aput patch apatch delete adelete query aquery",
    ),
    "sessions": ("Sessions", "Session AsyncSession"),
    "models": ("Requests and responses", "Request PreparedRequest Response AsyncResponse structures.CaseInsensitiveDict"),
    "configuration": (
        "Configuration",
        "TLSConfiguration TimeoutConfiguration RetryConfiguration RevocationConfiguration "
        "RevocationStrategy models.TransferProgress",
    ),
    "exceptions": (
        "Exceptions",
        "RequestException ConnectionError exceptions.SSLError HTTPError URLRequired "
        "TooManyRedirects ConnectTimeout ReadTimeout Timeout JSONDecodeError "
        "exceptions.InvalidJSONError exceptions.ProxyError exceptions.MissingSchema exceptions.InvalidSchema "
        "exceptions.InvalidURL exceptions.InvalidHeader exceptions.InvalidProxyURL exceptions.ChunkedEncodingError "
        "exceptions.ContentDecodingError exceptions.StreamConsumedError exceptions.RetryError "
        "exceptions.UnrewindableBodyError exceptions.MultiplexingError",
    ),
    "auth": (
        "Authentication",
        "auth.AuthBase auth.HTTPBasicAuth auth.HTTPProxyAuth auth.HTTPDigestAuth auth.AsyncAuthBase auth.AsyncHTTPDigestAuth",
    ),
    "hooks": (
        "Hooks and limiters",
        "hooks.LifeCycleHook hooks.AsyncLifeCycleHook LeakyBucketLimiter AsyncLeakyBucketLimiter "
        "TokenBucketLimiter AsyncTokenBucketLimiter",
    ),
    "cookies": (
        "Cookies",
        "utils.dict_from_cookiejar utils.add_dict_to_cookiejar cookies.cookiejar_from_dict "
        "cookies.RequestsCookieJar cookies.CookieConflictError",
    ),
    "status-codes": ("HTTP status codes", "codes"),
    "adapters": (
        "Transport adapters",
        "adapters.BaseAdapter adapters.HTTPAdapter adapters.AsyncBaseAdapter adapters.AsyncHTTPAdapter",
    ),
}


def prose(doc):
    doc = re.sub(r":(?:py:)?\w+:`~?([^`<]*?)(?:\s+<[^`]+>)?`", r"`\1`", doc)
    doc = re.sub(r"`([^`]+?)\s*<([^>]+)>`_", r"[\1](\2)", doc)
    doc = doc.replace("``", "`")
    doc = re.sub(
        r"^\.\. (note|warning|seealso)::\s*(.+)$",
        lambda m: f"**{m[1].replace('seealso', 'see also').capitalize()}** {m[2]}",
        doc,
        flags=re.M,
    )
    doc = re.sub(r"^\.\. versionadded:: (.+)$", r"*Added in \1.*", doc, flags=re.M)
    doc = re.sub(
        r"^\.\. code-block:: python\n\n((?:(?: +.*|)\n)* +[^\n]+)",
        lambda m: "```python\n" + textwrap.dedent(m[1]).strip() + "\n```",
        doc,
        flags=re.M,
    )
    doc = re.sub(r"^([ ]*>>> [^\n]+(?:\n[^\n]+)*)", lambda m: "```pycon\n" + textwrap.dedent(m[1]) + "\n```", doc, flags=re.M)
    return doc.replace("::\n", ":\n")


def display_value(text):
    text = re.sub(r"<object object at 0x[a-fA-F0-9]+>", "UNSET", text)
    text = re.sub(r" at 0x[a-fA-F0-9]+", "", text)
    text = re.sub(r"<([\w.]+): -?\d+>", r"\1", text)
    # Retry defaults are sets. Keep the published order stable across builds.
    return re.sub(r"frozenset\(\{([^}]+)\}\)", lambda m: "frozenset({" + ", ".join(sorted(m[1].split(", "))) + "})", text)


def signature(obj):
    try:
        sig = inspect.signature(obj)
    except (ValueError, TypeError):
        return ""
    # Let inspect place positional-only and keyword-only separators. Break at
    # parameter boundaries so commas inside annotations and defaults survive.
    params = [p for p in sig.parameters.values() if p.name not in ("self", "cls")]
    text = str(sig.replace(parameters=params))
    if params and len(text) > 72:
        head, _, tail = text.rpartition(")")
        parts = []
        # Consume each parameter once. A later name can end with an earlier one (base_url, url).
        for param in params:
            before, _, head = head.partition(str(param))
            parts.append(before.rstrip() + "\n    " + str(param))
        text = "".join(parts) + head + ",\n)" + tail
    text = re.sub(r"(: | -> )(['\"])(.*?)\2(?= = |,|\)|$)", r"\1\3", text)
    return display_value(text)


def attributes(obj):
    """Include the public instance attributes documented with #: comments."""
    notes = []
    for line in inspect.getsource(obj.__init__).splitlines():
        if line.strip().startswith("#:"):
            notes.append(line.strip()[2:].strip())
            continue
        match = re.match(r"\s*self\.([a-zA-Z]\w*)\s*[:=]", line)
        if notes and match:
            yield match[1], prose(" ".join(notes))
        notes = []


SESSION_FIELDS = {
    "resolver": ("Choose a DNS resolver or a list of resolver URLs. Use `hosts=` to route only matching names.", "dns"),
    "source_address": ("Bind outgoing sockets to a local address and port.", "interfaces"),
    "quic_cache_layer": ("Share a cache of origins that advertise HTTP/3 support.", "http3"),
    "retries": ("Set a retry count or supply a `RetryConfiguration`.", "errors"),
    "multiplexed": (
        "Return lazy responses when the protocol supports multiplexing. Submit the requests, then call `gather()`.",
        "multiplexing",
    ),
    "disable_http1": ("Exclude HTTP/1.1. For cleartext HTTP/2, the server must support h2c prior knowledge.", "http3"),
    "disable_http2": ("Exclude HTTP/2 from protocol negotiation.", "http3"),
    "disable_http3": ("Keep requests on TCP by excluding HTTP/3.", "http3"),
    "disable_ipv6": ("Use IPv4 addresses only.", "interfaces"),
    "disable_ipv4": ("Use IPv6 addresses only.", "interfaces"),
    "pool_connections": ("Limit the number of origin pools cached by each adapter.", "pooling"),
    "pool_maxsize": ("Set the connection capacity of each origin pool.", "pooling"),
    "happy_eyeballs": ("Race candidate addresses. Pass an integer to limit the number of parallel attempts.", "happy-eyeballs"),
    "keepalive_delay": ("Set the maximum connection age before replacement on reuse, in seconds.", "pooling"),
    "keepalive_idle_window": ("Set how long a connection must stay idle before a ping, in seconds.", "pooling"),
    "base_url": ("Set the URL prefix for relative request paths.", "user/advanced"),
    "timeout": ("Pass seconds or a `(connect, read)` pair. With `None`, the method sets the default.", "errors"),
    "headers": ("Merge these headers into each request.", "headers"),
    "auth": ("Set the default credentials or authentication handler.", "user/authentication"),
    "hooks": ("Register event callbacks or a lifecycle hook object.", "hooks"),
    "revocation_configuration": ("Choose a revocation policy. Pass `None` to skip OCSP and CRL checks.", "revocation"),
    "app": ("Send requests directly to a WSGI or ASGI application in this process.", "testing"),
    "params": ("Merge these query parameters into each request.", "methods"),
    "cookies": ("Start the session with a cookie mapping or cookie jar.", "cookies"),
    "proxies": ("Route requests through proxies by scheme or host.", "proxies"),
    "verify": (
        "Use the default trust store, a CA bundle path, a CA directory, PEM data or a certificate fingerprint.",
        "certificates",
    ),
    "cert": ("Supply a path, PEM data, a `(certificate, key)` pair or `(certificate, key, password)`.", "mtls"),
    "allow_incoming_cookies": (
        "Accept response cookies into the session jar. `False` still allows explicitly supplied outgoing cookies.",
        "cookies",
    ),
    "tls_configuration": ("Choose the TLS backend and configure the handshake.", "backends"),
    "json_encoder": ("Supply a callable that serializes `json=` values to `str` or `bytes`.", "bodies"),
}

HTTP_METHODS = frozenset(GROUPS["functions"][1].split())

REQUEST_FIELDS = {
    "method": "HTTP method, such as `GET` or `POST`.",
    "url": "Request URL. A session with a `base_url` also accepts a relative path.",
    "params": "Query parameters. Use a list of pairs to repeat a key.",
    "headers": "Headers to send with this request.",
    "cookies": "Supply a cookie mapping or cookie jar for this request.",
    "auth": "Pass a username and password pair or an [authentication handler](../user/authentication.md).",
    "allow_redirects": "Follow redirects automatically. Set this to `False` to inspect the first response.",
    "stream": "Set to `True` to read the body incrementally. [Streaming examples](../guide/streaming.md)",
    "verify": "Use a CA bundle, directory or fingerprint. [Certificate verification](../guide/certificates.md)",
    "cert": "Supply the client certificate and key for [mutual TLS](../guide/mtls.md).",
    "files": "Map form field names to files for a [multipart upload](../guide/uploads.md).",
    "timeout": "Pass seconds or a `(connect, read)` pair. [Timeout examples](../guide/errors.md#timeouts)",
    "hooks": "Register [callbacks](../guide/hooks.md) for request and response events.",
    "override_scheme": "With a session `base_url`, change the URL scheme for this request.",
    "json": "Serialize this object as the JSON request body.",
    "proxies": "Map URL schemes or hosts to [proxy URLs](../guide/proxies.md).",
    "tls_configuration": "Set TLS options for this request. [Configure TLS](../tools/session.md?section=tls)",
    "kwargs": "Additional options passed to the session’s `request()` method.",
}

GUIDES = {
    "functions": ("HTTP methods", "guide/methods"),
    "sessions": ("Session examples", "user/advanced"),
    "models": ("Read responses", "guide/responses"),
    "configuration": ("Build a session", "tools/session"),
    "exceptions": ("Exception navigator", "tools/exceptions"),
    "auth": ("Authentication guide", "user/authentication"),
    "hooks": ("Hook examples", "guide/hooks"),
    "cookies": ("Cookie examples", "guide/cookies"),
    "status-codes": ("Read responses", "guide/responses"),
    "adapters": ("Transport adapters", "guide/adapters"),
}


def type_links(annotation, links):
    def link(match):
        label = match[0]
        if label not in links:
            return label
        return f'<a href="{links[label]}">{label}</a>'

    return re.sub(r"\b[A-Za-z_]\w*\b", link, escape(annotation.replace("typing.", "")))


def parameter_rows(name, fields, params, links):
    rows = []
    for field in fields:
        key = field.name
        if key in ("self", "cls"):
            continue
        note = params.get(key, "")
        if not note and field.annotation is field.empty and field.default is field.empty:
            continue
        label = {field.VAR_KEYWORD: "**", field.VAR_POSITIONAL: "*"}.get(field.kind, "") + key
        annotation = field.annotation
        if not isinstance(annotation, str):
            annotation = "" if annotation is field.empty else inspect.formatannotation(annotation)
        annotation = annotation.replace("_TYPE_TIMEOUT_INTERNAL", "float | int | None")
        if field.default is field.empty:
            default = "Required" if label == key else "Optional"
        else:
            value = str(field).split(" = " if field.annotation is not field.empty else "=", 1)[-1]
            value = display_value(value)
            if value == "_TYPE_DEFAULT.token":
                value = "System default"
            default = f"<code>{escape(value)}</code>"
        field_type = type_links(annotation, links)
        if note and "<a " in field_type:
            # A summary is itself a control. Give the type links their own focus stops in the expanded row.
            note += f'\n\n<p class="param-type">Type reference · {field_type}</p>'
            field_type = escape(annotation.replace("typing.", ""))
        row = f'<code>{label}</code><span class="param-type">{field_type}</span><span class="param-default">{default}</span>'
        if note:
            rows.append(
                f'<details class="api-param" id="{name}--{key}" markdown="1">\n<summary>{row}</summary>\n\n{note}\n\n</details>'
            )
        else:
            rows.append(f'<div class="api-param">{row}</div>')
    if not rows:
        return ""
    expanded = " open" if len(rows) <= 4 or name in ("niquests.Session", "niquests.AsyncSession") else ""
    return (
        f'<details class="api-parameters" markdown="1"{expanded}>\n'
        f"<summary>Parameters <span>{len(rows)}</span></summary>\n\n"
        '<div class="param-head"><span>Name</span><span>Type</span><span>Default</span></div>\n\n'
        + "\n\n".join(rows)
        + "\n\n</details>"
    )


def describe(name, obj, level, spec, links):
    target = obj.fget if isinstance(obj, property) else obj
    sig = signature(target) if callable(target) else ""
    doc = inspect.getdoc(obj) or ""
    if inspect.isclass(obj) and issubclass(obj, Enum):
        sig = ""
        doc = "Available values\n\n" + "\n".join(f"- `{member.name}`" for member in obj)
    elif obj in (niquests.Session, niquests.AsyncSession):
        doc = "Reuse connections, cookies and settings across requests."
    elif obj is niquests.TLSConfiguration:
        doc = "Choose a TLS engine and handshake options. See [TLS backends](../guide/backends.md)."
    elif obj is niquests.RevocationConfiguration:
        doc = "Set the certificate status policy. See [OCSP and CRL](../guide/revocation.md)."
    elif obj in (niquests.TimeoutConfiguration, niquests.RetryConfiguration):
        intro = (
            "Set connection and read timeouts in seconds."
            if obj is niquests.TimeoutConfiguration
            else "Choose which requests to retry and how long to wait between attempts."
        )
        doc = intro + "\n" + doc[doc.index(":param ") :] if ":param " in doc else intro
    if name == "niquests.codes":
        doc = inspect.getdoc(niquests.status_codes) or ""
    async_ = inspect.iscoroutinefunction(target) or inspect.isasyncgenfunction(target)
    title = name if level == 2 else name.rsplit(".", 1)[-1]
    description, *fields = re.split(r"^:(?=(?:param |raises? |return|rtype|type ))", doc, flags=re.M)
    if inspect.isclass(obj):
        kind = "class"
    elif isinstance(obj, property):
        kind = "property"
    elif callable(obj):
        kind = ("async " if async_ else "") + ("function" if level == 2 else "method")
    else:
        kind = "attribute"
    lines = [f'{"#" * level} `{title}` {{ #{name} data-kind="{kind}" }}']
    lead, _, body = prose(description.strip()).partition("\n\n")
    if lead:
        lines.append(lead)
    if sig and not isinstance(obj, property):
        prefix = "await " if async_ and not inspect.isasyncgenfunction(target) else ""
        lines.append(f"```{{.python .signature}}\n{prefix}{title}{sig}\n```")
    if name in ("niquests.get", "niquests.aget", "niquests.Session", "niquests.AsyncSession"):
        is_async = name in ("niquests.aget", "niquests.AsyncSession")
        wait = "await " if is_async else ""
        if name.endswith("Session"):
            context = "async with" if is_async else "with"
            example = (
                f'{context} {name}(base_url="https://httpbingo.org") as session:\n'
                f'    response = {wait}session.get("/get", params={{"page": 1}})\n'
                '    print(response.json()["args"])'
            )
        else:
            example = f'response = {wait}{name}("https://httpbingo.org/get")\nprint(response.status_code)'
        if is_async:
            example = "import asyncio\nimport niquests\n\n\nasync def main():\n" + textwrap.indent(example, "    ")
            example += "\n\n\nasyncio.run(main())"
        else:
            example = "import niquests\n\n" + example
        lines.append(f"```{{.python .play}}\n{example}\n```")
    elif body:
        lines.append(body)
    params, outcomes = {}, []
    for field in fields:
        key, _, value = field.partition(":")
        value = prose(" ".join(value.split())).removeprefix("(optional) ")
        if key.startswith(("type ", "rtype")):
            continue
        if key.startswith("param "):
            params[key.split()[-1].lstrip("\\*")] = value
        elif key.startswith("raise"):
            error = key.split()[-1].replace("requests.exceptions.", "niquests.exceptions.")
            outcomes.append(f"**Raises** `{error}` — {value}")
        elif value:
            outcomes.append(f"**Returns** {value}")
    if obj in (niquests.Session, niquests.AsyncSession):
        params = {}
        for key, (note, path) in SESSION_FIELDS.items():
            section = path if "/" in path else "guide/" + path
            params[key] = f"{note} [Read the guide](../{section}.md)"
        if obj is niquests.AsyncSession:
            params["app"] = "Send requests directly to an [ASGI application](../guide/testing.md) in this process."
        lines.append("[Build your session](../tools/session.md) · [Connection pooling](../guide/pooling.md)")
    elif name.rsplit(".", 1)[-1] in HTTP_METHODS and name.rsplit(".", 1)[0] in (
        "niquests",
        "niquests.Session",
        "niquests.AsyncSession",
    ):
        params.update(REQUEST_FIELDS)
        if name.count(".") == 1:
            params["url"] = "Full URL for the request, including the scheme."
        if name.endswith((".request", ".arequest")):
            lines.append("[Choose a method](../guide/methods.md) · [Send a body](../guide/bodies.md)")
    elif name.endswith(".gather"):
        params.update(
            responses="Pass specific lazy responses, or omit them to resolve all pending responses.",
            max_fetch="Limit how many pending responses to resolve during this call.",
        )
        lines.append(
            "[Submit requests together](../guide/multiplexing.md) · [See the scheduler](../tools/architecture.md#scheduler)"
        )
    elif obj is niquests.TLSConfiguration:
        params.update(
            backend="Select OpenSSL, Rustls or BoringSSL.",
            min_version="Lowest TLS version to negotiate.",
            max_version="Highest TLS version to negotiate.",
            ciphers="Cipher suites to offer.",
            assert_hostname="Override the hostname used for verification or pass `False` to skip hostname matching.",
        )
        lines.append("[Configure TLS in the session builder](../tools/session.md?section=tls)")
    elif obj is niquests.TimeoutConfiguration:
        params.update(
            total="Combined connect and read budget in seconds. The read limit uses the time left after connecting.",
            connect="Seconds to wait for each connection attempt.",
            read="Maximum interval in seconds between consecutive reads.",
        )
        lines.append("[Set a timeout](../guide/errors.md#timeouts)")
    elif obj is niquests.RetryConfiguration:
        lines.append("[Retry a rate-limited request](../cookbook/retries.md)")
    elif obj is niquests.RevocationConfiguration:
        params.update(
            strategy="Choose how to combine OCSP and CRL checks.",
            strict_mode="Reject unknown OCSP status and warn when checks fail.",
        )
        lines.append("[Revocation checks](../guide/revocation.md)")
    elif name.endswith((".iter_content", ".iter_lines", ".iter_raw")):
        params.update(
            chunk_size="Requested read size in bytes. Decoding can change the size of the returned chunks.",
            decode_unicode="Decode the body using the response encoding when available.",
            delimiter="Split on this separator instead of line boundaries.",
        )
        lines.append("[Streaming examples](../guide/streaming.md)")
    elif name.endswith(".json"):
        lines.append("[Decode a JSON response](../guide/responses.md#json-response-content)")
    elif name.endswith(".raise_for_status"):
        lines.append("[Handle HTTP errors](../guide/errors.md)")
    if sig and not isinstance(obj, property):
        fields = inspect.signature(target).parameters
        params = {key: note for key, note in params.items() if key in fields}
        rows = parameter_rows(name, fields.values(), params, links)
        if rows:
            lines.append(rows)
    lines.extend(outcomes)
    spec[name] = dict(kind=kind, signature=sig, description=description.strip(), parameters=params, is_async=async_)
    return "\n\n".join(lines)


def inventory(symbols, pages, redirects):
    """Publish objects.inv for other projects that link to the documentation."""
    entries = {}

    def add(name, role, url, title="-"):
        priority = -1 if role.startswith("std:") else 1
        entries[name, role] = f"{name} {role} {priority} {url} {title}\n"

    for name, info in symbols.items():
        kind = info["kind"].removeprefix("async ")
        if kind == "type alias":
            kind = "data"
        if kind == "class":
            module, attr = name.rsplit(".", 1)
            cls = getattr(importlib.import_module(module), attr)
            if issubclass(cls, BaseException):
                kind = "exception"
            # Keep links to the defining module for re-exported classes.
            if cls.__module__.startswith("niquests."):
                add(f"{cls.__module__}.{attr}", "py:" + kind, info["href"])
        add(name, "py:" + kind, info["href"])

    for route, (title, _) in pages.items():
        add(route or "index", "std:doc", route + "/" if route else "./", title)
    add("dev/httpx", "std:doc", "dev/migrate/#httpx", "Migrate from HTTPX")
    for name in ("genindex", "modindex", "py-modindex"):
        add(name, "std:label", "api/", "API references")
    add("search", "std:label", "discover/#__search", "Search")

    # Reuse the old named labels and the same destinations as the HTML redirects.
    labels = json.loads(Path(__file__).with_name("labels.json").read_text())
    for path, headings in labels.items():
        for label, title in headings.items():
            target = redirects[path].get(label, f"{path}#{label}")
            add(label, "std:label", target.replace("#", "/#"), title)
    for alias, target in redirects["api"].items():
        if alias.startswith("module-"):
            add(alias.removeprefix("module-"), "py:module", target.replace("#", "/#"))
        elif alias.startswith("niquests.") and alias not in symbols:
            role = "py:class" if alias.endswith(".CaseInsensitiveDict") else "py:method"
            add(alias, role, target.replace("#", "/#"))
    add("niquests.models", "py:module", "api/models/")
    # These three objects also had links under different roles in the old reference.
    add("niquests.cookies.CookieConflictError", "py:class", symbols["niquests.cookies.CookieConflictError"]["href"])
    for name in ("niquests.RetryConfiguration", "niquests.TimeoutConfiguration"):
        add(name, "py:attribute", symbols[name]["href"])

    header = (
        "# Sphinx inventory version 2\n# Project: Niquests\n"
        f"# Version: {niquests.__version__}\n# The remainder of this file is compressed using zlib.\n"
    )
    return header.encode() + zlib.compress("".join(sorted(entries.values())).encode())


def generate(folder):
    folder.mkdir(exist_ok=True)
    spec = {}
    intro = [
        "# API references { #api-reference }",
        f"Browse Niquests {niquests.__version__} by topic or look up a Python name. "
        "For a first request, start with the [Quickstart](../user/quickstart.md).",
    ]
    anchors = {}
    types = ["# Type aliases", "Import reusable annotations from `niquests.typing`."]
    source = Path(niquests.__file__).with_name("typing.py").read_text()
    # TLSVerifyType has separate definitions for older Python versions.
    # Publish the first declaration in source order for each public alias.
    aliases = (node for node in ast.walk(ast.parse(source)) if isinstance(node, (ast.Assign, ast.AnnAssign)))
    for node in sorted(aliases, key=lambda node: node.lineno):
        target = node.target if isinstance(node, ast.AnnAssign) else node.targets[0]
        if not isinstance(target, ast.Name) or target.id.startswith("_"):
            continue
        key = "niquests.typing." + target.id
        if key in anchors:
            continue
        text = ast.get_source_segment(source, node)
        types.append(f'## `{target.id}` {{ #{key} data-kind="type alias" }}\n\n```python\n{text}\n```')
        spec[key] = {"kind": "type alias", "definition": text}
        anchors[key] = "api/typing#" + key
    type_links = {name.split(".")[-1]: "typing.md#" + name for name in anchors}
    for topic, (_, paths) in GROUPS.items():
        for path in paths.split():
            type_links[path.split(".")[-1]] = f"{topic}.md#niquests.{path}"
    for page, (title, names) in GROUPS.items():
        anchor = " { #cookies-and-status-codes }" if page == "cookies" else ""
        label, guide = GUIDES[page]
        lines = ["# " + title + anchor, f"[{label}](../{guide}.md) · [Find a symbol](index.md)"]
        intro.append(f"## [{title}]({page}.md){anchor}")
        links = []
        for path in names.split():
            name = "niquests." + path
            module, attr = name.rsplit(".", 1)
            obj = getattr(importlib.import_module(module), attr)
            links.append(f"[`{attr}`]({page}.md#{name})")
            lines.append(describe(name, obj, 2, spec, type_links))
            if inspect.isclass(obj) and not issubclass(obj, BaseException):
                if obj in (
                    niquests.Response,
                    niquests.AsyncResponse,
                    niquests.PreparedRequest,
                    niquests.Session,
                    niquests.AsyncSession,
                ):
                    for field, description in attributes(obj):
                        key = f"{name}.{field}"
                        lines.append(f'### `{field}` {{ #{key} data-kind="attribute" }}\n\n{description}')
                        spec[key] = {"kind": "attribute", "description": description}
                for member, item in inspect.getmembers_static(obj):
                    if name + "." + member in spec:
                        continue
                    if member.startswith("_") or not (inspect.isfunction(item) or isinstance(item, property)):
                        continue
                    lines.append(describe(f"{name}.{member}", item, 3, spec, type_links))
        intro.append(" ".join(links))
        (folder / f"{page}.md").write_text("\n\n".join(lines) + "\n")
        anchors.update({key: f"api/{page}#{key}" for key in spec if key not in anchors})
    intro.append("## [Type aliases](typing.md)\n\nRequest bodies, hooks, resolvers and gateway applications.")
    (folder / "index.md").write_text("\n\n".join(intro) + "\n")
    for key, path in anchors.items():
        spec[key]["href"] = path.replace("#", "/#", 1)
    (folder / "typing.md").write_text("\n\n".join(types) + "\n")
    (folder.parent / "api.json").write_text(json.dumps({"version": niquests.__version__, "symbols": spec}, indent=2) + "\n")
    return anchors
