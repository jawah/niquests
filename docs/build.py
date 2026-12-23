"""Build the Zensical site, static exports and the matching browser wheel."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import zipfile
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import tomllib
from hatchling.build import build_wheel

DOCS = Path(__file__).resolve().parent
ROOT = DOCS.parent
SOURCE = DOCS / "_build/markdown"
SITE = DOCS / "_build/zensical"
# Resolve both API imports from the same source tree as the browser wheel.
sys.path.insert(0, str(ROOT / "src"))

import manual as examples  # noqa: E402
import record  # noqa: E402
import reference  # noqa: E402

import niquests  # noqa: E402


def markdown_files():
    return sorted(SOURCE.rglob("*.md"))


def monthly_downloads(preview):
    """Keep local builds reproducible and publishing independent of PyPI Stats availability."""
    count, as_of = 1_730_346, date(2026, 12, 22)
    if os.getenv("READTHEDOCS") and not preview:
        try:
            response = niquests.get("https://pypistats.org/api/packages/niquests/recent", timeout=4, retries=0)
            response.raise_for_status()
            recent = response.json()["data"]["last_month"]
            if type(recent) is int and recent > 0:
                count, as_of = recent, date.today()
        except (OSError, ValueError, KeyError, TypeError) as error:
            print(f"Using the PyPI Stats snapshot ({error})")
    return {
        "label": f"{count / 1_000_000:.1f}M" if count >= 1_000_000 else f"{count:,}",
        "count": f"{count:,}",
        "date": f"{as_of:%d %b %Y}",
    }


def page_metadata(path, base, pages, agent_notes, preview, samples, recordings, keys, moved):
    route = path.with_suffix("").as_posix().removesuffix("/index")
    if route == "index":
        route = ""
    title, description = pages[route]
    contributor = route == "tools/architecture" or route.startswith("dev/contributing")
    url = base + (route + "/" if route else "")
    graph = {"@context": "https://schema.org", "url": url, "name": title, "description": description, "inLanguage": "en"}
    if not route:
        graph.update({"@type": "WebSite", "name": "Niquests", "alternateName": "Niquests documentation"})
    else:
        landing = route in {"cookbook", "discover", "playground"} or route.startswith("tools/")
        graph["@type"] = "WebPage" if landing else "TechArticle"
        trail = [("Niquests", base)]
        if route.startswith("cookbook/"):
            trail.append(("Examples", base + "cookbook/"))
        elif route.startswith("extensions/"):
            trail.append(("Extensions", base + "community/extensions/"))
        elif route.startswith("api/"):
            trail.append(("API references", base + "api/"))
        elif contributor and route != "dev/contributing":
            trail.append(("Contribute", base + "dev/contributing/"))
        elif route.startswith(("guide/", "tools/")):
            trail.append(("Discover Niquests", base + "discover/"))
        trail.append((title, url))
        graph["breadcrumb"] = {
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": i, "name": name, "item": href} for i, (name, href) in enumerate(trail, 1)
            ],
        }
    data = {
        "release": niquests.__version__,
        "markdown": "markdown/" + path.as_posix(),
        "search_title": title if "Niquests" in title else title + " · Niquests",
        "og_type": "article" if graph["@type"] == "TechArticle" else "website",
        "description": description,
        "preview": preview,
        "schema": json.dumps(graph, ensure_ascii=False).replace("<", "\\u003c"),
    }
    if contributor:
        data["contributor"] = True
    if route in agent_notes:
        data["agent_note"] = agent_notes[route]
    if route == "dev/contributing/running-tests":
        data["test_areas"] = [[key, title] for key, (title, _) in examples.TEST_AREAS.items()]
    if route in moved:
        data["moved"] = json.dumps({key: target.replace("#", "/#") for key, target in moved[route].items()})
    if not route:
        keys = record.HOME
        data["downloads"] = monthly_downloads(preview)
        # Mean elapsed seconds for the 1,000-request HTTPBingo run in README@40e62b27.
        elapsed = [("Niquests", "HTTP/2", 0.450), ("aiohttp", "HTTP/1.1", 1.458), ("HTTPX", "HTTP/2", 1.877)]
        fastest = min(seconds for _, _, seconds in elapsed)
        data["throughput"] = [
            [client, protocol, f"{1000 / seconds:,.0f}", round(fastest / seconds * 100, 2), round(seconds * 1000)]
            for client, protocol, seconds in elapsed
        ]
        comparison = recordings["examples"]["multiplexing"]["comparison"]
        data["comparison"] = {
            **comparison,
            "duration": max(span[1] for mode in ("sequential", "multiplexed") for span in comparison[mode].values()),
        }
        data["samples"] = {key: samples[key] for key in [*keys, "websockets"]}
    if keys:
        selection = {key: recordings["examples"][key] for key in keys}
        data["recordings"] = json.dumps({**recordings, "examples": selection}).replace("<", "\\u003c")
    return "".join(f"{key}: {json.dumps(value, ensure_ascii=False)}\n" for key, value in data.items())


def install_tabs(match):
    """Render a one-line pip example with the same extras and constraints for each tool."""
    pip, packages = match.groups()
    if not all(re.fullmatch(r'\w[\w.-]*|"\w[\w.,=<>!~\[\]-]*"', spec) for spec in packages.split()):
        return match[0]
    commands = (("pip", pip), ("uv", "uv add"), ("PDM", "pdm add"), ("Poetry", "poetry add"))
    tabs = "\n\n".join(f'=== "{name}"\n\n    ```sh\n    {cmd} {packages}\n    ```' for name, cmd in commands)
    # Otherwise an adjacent Sync/Async example joins the package manager tabs.
    return tabs + "\n\n<!-- end installation options -->"


def version_link(match):
    version = match[1]
    target = version + ".0" if version.count(".") == 1 else version
    return f"[Added in {version}](../community/updates.md#v{target}){{ .version-link }}"


def redirect(path, fallback, mapping, base, default_hash=""):
    """Preserve bookmarks and shared settings when guides move."""
    output = SITE / (path + ".html")
    output.parent.mkdir(exist_ok=True, parents=True)
    prefix = "../" * path.count("/")
    targets = {k: prefix + v.replace("#", "/#") for k, v in mapping.items()}
    url = prefix + fallback + "/"
    migrate = ""
    if path == "tools/tls/index":
        # The former TLS builder used mode for the backend. The session builder uses it for sync/async.
        migrate = """
        const params = target.searchParams;
        if (params.has("mode")) params.set("backend", params.get("mode"));
        params.delete("mode");
        params.set("section", "tls");
        """
    output.write_text(
        f'<!doctype html><meta charset="utf-8"><title>Niquests</title><meta name="robots" content="noindex">'
        f'<link rel="canonical" href="{base}{fallback}/">'
        f'<noscript><meta http-equiv="refresh" content="0;url={url}{default_hash}"></noscript>'
        f'<a href="{url}{default_hash}">Continue to the guide</a>'
        f"""<script>
        const urls = {json.dumps(targets)};
        const key = location.hash.slice(1);
        const target = new URL(document.querySelector("a").href);
        if (Object.hasOwn(urls, key)) target.href = new URL(urls[key], location.href).href;
        else if (location.hash) target.hash = location.hash;
        target.search = location.search;
        {migrate}
        location.replace(target.href);
        </script>\n"""
    )


def releases():
    """Keep the original changelog authoritative and separate headings from Markdown lists."""
    text = (ROOT / "HISTORY.md").read_text()
    heading = re.compile(r"^(.+)\n-{3,}[ \t]*$", re.M)
    sections = list(heading.finditer(text))
    plain = ["# Release notes"]
    parts = ["---\ntemplate: releases.html\nhide: [toc]\n---\n"]
    for i, match in enumerate(sections):
        version, _, stamp = match[1].partition(" (")
        stamp = stamp.rstrip(")")
        label = date.fromisoformat(stamp).strftime("%d %B %Y").lstrip("0") if stamp else "Unreleased"
        body = text[match.end() : sections[i + 1].start() if i + 1 < len(sections) else None].strip()
        body = re.sub(r"^-\n\n    (.+)\n\n    :   -   ", r"- \1\n    - ", body, flags=re.M)
        body = re.sub(r"^        -   ", "    - ", body, flags=re.M)
        # Indent paragraphs and examples that continue a list item. Python-Markdown
        # requires four spaces here, while GitHub accepts two.
        body = re.sub(r"^  ```python\n.*?^  ```", lambda m: textwrap.indent(m[0], "  "), body, flags=re.M | re.S)
        body = re.sub(r"^  (?=\S)", "    ", body, flags=re.M)
        body = re.sub(r"^    (.+?)(?=\n- )", r"    \1\n", body, flags=re.M)
        plain.extend(["## " + match[1], re.sub(r"^(\*\*.+\*\*)$", r"\1\n", body, flags=re.M)])
        groups = re.split(r"^\*\*([^*\n]+)\*\*[ \t]*$", body, flags=re.M)
        old_id = version.replace(".", "") + "-" + stamp
        parts.extend(
            [
                f'<section class="release" data-version="{version}" data-date="{stamp or label}" markdown="1">',
                f'<span id="{old_id}" class="old-fragment"></span>',
                f"## {version} {{ #v{version} }}",
                f'<time datetime="{stamp}">{label}</time>',
            ]
        )
        if groups[0].strip():
            groups = ["", "Release"] + groups
        for title, changes in zip(groups[1::2], groups[2::2]):
            title = title.rstrip(":")
            parts.append(f'<div class="changes" data-label="{title}" markdown="1">')
            if title != "Release":
                parts.append(f"### {title} {{ #v{version}-{title.lower().replace(' ', '-')} }}")
            parts.extend([changes.strip(), "</div>"])
        parts.append("</section>")
    (SOURCE / "community/updates.md").write_text("\n\n".join(parts) + "\n")
    return "\n\n".join(plain) + "\n"


def build():
    os.chdir(ROOT)
    if SOURCE.exists():
        shutil.rmtree(SOURCE)
    shutil.copytree(DOCS / "content", SOURCE)
    redirects = json.loads((DOCS / "redirects.json").read_text())
    symbols = reference.generate(SOURCE / "api")
    redirects["api"].update(symbols)
    redirects["user/advanced"].update({key: url for key, url in symbols.items() if key.startswith("niquests.hooks.")})
    (SOURCE / "tools/exceptions.md").write_text(examples.exceptions(redirects["api"]))
    # Old .html bookmarks and directory URLs should reach a moved heading in one hop.
    moved = {}
    for path, headings in json.loads((DOCS / "fragments.json").read_text()).items():
        moved[path] = {key: value if "#" in value else f"{value}#{key}" for key, value in headings.items()}
        if path in redirects:
            redirects[path].update(moved[path])
    samples = record.examples()
    recordings = json.loads(record.OUTPUT.read_text())
    record.check(samples, recordings, niquests.__version__)
    samples["websockets"] = examples.echo(SOURCE)
    changelog = releases()
    config = (ROOT / "zensical.toml").read_text()
    project = tomllib.loads(config)["project"]
    default_url = project["site_url"]
    # Give changed theme assets new URLs, including cached browser tab icons.
    for asset in [
        project["theme"]["logo"],
        project["theme"]["favicon"],
        *project["extra_css"],
        *project["extra_javascript"],
        *project["extra"]["styles"].values(),
    ]:
        revision = hashlib.sha256((SOURCE / asset).read_bytes()).hexdigest()[:12]
        config = config.replace(json.dumps(asset), json.dumps(f"{asset}?v={revision}"))
    preview = os.getenv("READTHEDOCS_VERSION_TYPE") == "external"
    deployed_url = (os.getenv("READTHEDOCS_CANONICAL_URL") or default_url).rstrip("/") + "/"
    site_url = default_url if preview else deployed_url
    examples.cookbook(SOURCE, site_url)
    pages = json.loads((DOCS / "pages.json").read_text())
    agent_notes = json.loads((DOCS / "agent.json").read_text())
    # Home has no page menu. Migration builds its prompt for the selected client.
    expected = set(pages) - {"", "dev/migrate"}
    assert set(agent_notes) == expected, f"Check docs/agent.json routes: {set(agent_notes) ^ expected}"
    exports = {}
    inline_names = set()
    for page in markdown_files():
        path = page.relative_to(SOURCE)
        source = page.read_text()
        if path.name == "agents.md":
            source = source.replace("{{site_url}}", site_url)
        if path.as_posix() == "tools/architecture.md":
            source = source.replace("{{code_map}}", examples.code_map(ROOT, project["repo_url"]))
        raw = changelog if path.as_posix() == "community/updates.md" else source
        exports[path] = examples.export_markdown(path, raw, site_url)
        if path.parts[0] in ("guide", "user", "cookbook", "dev", "tools"):
            inline_names.update(re.findall(r"`([\w.]+)(?:\(\))?`", source))
        # Leave transcripts, multi-step recipes and tool-specific flags alone.
        source = re.sub(r"^```sh\n((?:python -m )?pip install) (.+)\n```$", install_tabs, source, flags=re.M)
        if path.parts[0] in ("guide", "user"):
            source = re.sub(r"^\*Added in v?(\d+\.\d+(?:\.\d+)?)\.\*$", version_link, source, flags=re.M)
        keys = [name for _, name, _ in record.FENCE.findall(source)]
        metadata = page_metadata(path, site_url, pages, agent_notes, preview, samples, recordings, keys, moved)
        if source.startswith("---\n"):
            source = source[4:]
        else:
            source = "---\n" + source
        page.write_text("---\n" + metadata + source)
    # Keep guide previews small. Include only public names used in the manual.
    symbols = json.loads((SOURCE / "api.json").read_text())["symbols"]
    previews = {}
    for key, entry in symbols.items():
        if key in inline_names or key.removeprefix("niquests.") in inline_names:
            lead = reference.prose(entry.get("description", "")).split("\n\n")[0]
            previews[key] = [entry["href"], " ".join(lead.replace("`", "").split())[:220]]
    (SOURCE / "previews.json").write_text(json.dumps(previews) + "\n")
    with tempfile.NamedTemporaryFile(mode="w", dir=ROOT, suffix=".toml", delete_on_close=False) as compiled:
        compiled.write(config.replace(json.dumps(default_url), json.dumps(site_url)))
        compiled.close()
        subprocess.run(["zensical", "build", "--clean", "-f", compiled.name, *sys.argv[1:]], check=True)
    if preview and deployed_url != site_url:
        # A nested 404 needs root-relative links under the preview version, even though
        # canonical links on the indexed pages always point to the public manual.
        missing = SITE / "404.html"
        prefix = urlsplit(site_url).path.rstrip("/")
        deployed = urlsplit(deployed_url).path.rstrip("/")
        missing.write_text(missing.read_text().replace(f'"{prefix}', f'"{deployed}'))
    directory = [
        "# Niquests",
        "",
        f"> Niquests {niquests.__version__} is a Python HTTP client with the Requests API, async sessions, HTTP/2 and HTTP/3.",
        "",
        "Check the installed version and runtime first. Use `asyncio.run()` in scripts. "
        "In an existing event loop, await the coroutine directly.",
        "",
        "## Start here",
        "",
    ]
    first = {
        "user/quickstart.md": "Send your first Python HTTP request",
        "user/install.md": "Install Niquests",
        "dev/migrate.md": "Migrate from Requests, HTTPX or aiohttp",
        "user/advanced.md": "Reuse a session",
        "guide/async.md": "Make async HTTP requests with asyncio",
        "guide/multiplexing.md": "Choose multiplexed=True and resolve lazy responses",
        "guide/http3.md": "Use HTTP/2 or HTTP/3 over QUIC",
        "api/sessions.md": "Session and AsyncSession parameters",
        "agents.md": "Install the Niquests skill",
    }
    for name, title in first.items():
        description = pages[name.removesuffix(".md")][1]
        directory.append(f"- [{title}]({site_url}markdown/{name}) — {description}")
    directory.extend(
        [
            "",
            "## Reference files",
            "",
            f"- [Public API signatures and parameters]({site_url}api.json)",
            f"- [All pages in one file]({site_url}llms-full.txt)",
            "",
            "## All other pages",
            "",
        ]
    )
    for path, text in exports.items():
        target = SITE / "markdown" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        if path.as_posix() not in first:
            title = re.search(r"^# (.+?)(?: \{ #.+\})?$", text, re.M)[1]
            directory.append(f"- [{title}]({site_url}markdown/{path.as_posix()})")
    (SITE / "llms.txt").write_text("\n".join(directory) + "\n")
    (SITE / "llms-full.txt").write_text("\n".join(exports.values()))
    (SITE / "objects.inv").write_bytes(reference.inventory(symbols, pages, redirects))
    for path, anchors in redirects.items():
        target, fragment = examples.DIRECTORY_REDIRECTS.get(path, (path, ""))
        redirect(path, target, anchors, site_url, fragment)
    for path, (target, fragment) in examples.DIRECTORY_REDIRECTS.items():
        redirect(path + "/index", target, redirects.get(path, {}), site_url, fragment)
    for index in ("genindex", "py-modindex"):
        redirect(index, "api", {}, site_url)
    redirect("search", "discover", {}, site_url, "#__search")
    wheels = SITE / "wheels"
    wheels.mkdir(exist_ok=True)
    build_wheel(str(wheels))
    skill = ROOT / "skills/niquests"
    with zipfile.ZipFile(SITE / "niquests-skill.zip", "w", zipfile.ZIP_DEFLATED) as archive, tarfile.open(
        SITE / "niquests-skill.tar.gz", "w:gz"
    ) as tar:
        for path in sorted(skill.rglob("*")):
            if path.is_file() and path.suffix in {".md", ".yaml"}:
                name = path.relative_to(skill.parent)
                archive.write(path, name)
                tar.add(path, name)
    print("Serving files in", SITE)


if __name__ == "__main__":
    build()
