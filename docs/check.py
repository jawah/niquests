"""Verify the rendered site and all its local links without requiring network access."""

from __future__ import annotations

import ast
import builtins
import json
import os
import re
import symtable
import tarfile
import textwrap
import xml.etree.ElementTree as ET
import zipfile
import zlib
from collections import Counter
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

import manual
import record
from bs4 import BeautifulSoup

DOCS = Path(__file__).resolve().parent
SITE = DOCS / "_build/zensical"


def check_search(page, name, url, base):
    preview = os.getenv("READTHEDOCS_VERSION_TYPE") == "external"
    assert len(page.select("h1")) == 1, name
    assert not page.select_one('a[id^="__codelineno"], .api-param summary a'), name
    assert len(page.select("title:not(svg title)")) == 1, name
    assert len(page.select('link[rel="canonical"]')) == 1, name
    assert page.select_one('link[rel="canonical"]')["href"] == url, name
    logo = urljoin(url, page.select_one("header .brand img")["src"])
    icons = {urljoin(url, link["href"]) for link in page.select('link[rel="icon"]')}
    assert logo in icons and any(icon.partition("?")[0] == base + "favicon.ico" for icon in icons), name
    assert bool(page.select_one("meta[name=robots][content=noindex]")) == preview, name
    assert bool(page.select_one("#__analytics")) == (not preview), name
    title = page.title.get_text(strip=True)
    description = page.select_one('meta[name="description"]')["content"]
    assert title and description and "Niquests" in title, name
    assert page.select_one('meta[property="og:title"]')["content"] == title, name
    assert page.select_one('meta[property="og:description"]')["content"] == description, name
    assert page.select_one('meta[property="og:url"]')["content"] == url, name
    assert page.select_one('meta[property="og:image"]')["content"] == base + "assets/share.png", name
    graph = json.loads(page.select_one('script[type="application/ld+json"]').string)
    assert graph["url"] == url and graph["description"] == description, name
    assert (graph["@type"] == "WebSite") == (name == "index.html"), name
    kind = "article" if graph["@type"] == "TechArticle" else "website"
    assert page.select_one('meta[property="og:type"]')["content"] == kind, name
    if name != "index.html":
        trail = graph["breadcrumb"]["itemListElement"]
        assert trail[0]["item"] == base and trail[-1]["item"] == url, name
        assert [x["position"] for x in trail] == list(range(1, len(trail) + 1)), name
    return title, description


def check_history(page):
    # Compare each entry separately so merged lists cannot pass a global count.
    history = (DOCS.parent / "HISTORY.md").read_text()
    entries = re.split(r"^(.+)\n-{3,}[ \t]*$", history, flags=re.M)
    sections = page.select("section.release")
    assert len(sections) == len(entries[1::2]) > 0
    for section, title, body in zip(sections, entries[1::2], entries[2::2]):
        assert section["data-version"] == title.split(" (")[0], title
        assert len(section.select(".changes > ul > li")) == len(re.findall(r"^-(?: |$)", body, flags=re.M)), title
        for code in section.select(".language-python code"):
            ast.parse(code.get_text(), filename=title)
    print(f"Checked {len(sections)} releases")


def check_commands(page, name):
    examples = page.select("article .language-sh pre > code")
    if not examples:
        return
    template = page.find("template", id="command-tools")
    assert template and template.find("button", class_="command-copy"), name
    for example in examples:
        command = example.get_text().strip()
        assert not command.startswith("$ "), name
        prefix = re.fullmatch(r"(?:python -m )?pip install (.+)", command)
        group = example.find_parent(class_="tabbed-set")
        if not prefix or not group:
            continue
        labels = [label.get_text() for label in group.select(".tabbed-labels label")]
        assert labels == ["pip", "uv", "PDM", "Poetry"], (name, labels)
        variants = [code.get_text().strip() for code in group.select("code")]
        assert variants == [command, *(f"{tool} add {prefix[1]}" for tool in ("uv", "pdm", "poetry"))], name


def check_examples(page, name, counts):
    if name.startswith("community/updates/"):
        return  # Historical release notes.
    for block in page.select("article .language-python"):
        if name.startswith("api/") and "play" not in block["class"]:
            continue  # Generated signatures and docstrings.
        kinds = [
            "recording" if k.startswith("record-") else k
            for k in block["class"]
            if k in {"play", "download", "snippet"} or k.startswith("record-")
        ]
        assert len(kinds) == 1, (name, block["class"])
        kind = kinds[0]
        assert ("local-setup" in block["class"]) == (kind == "download"), (name, block["class"])
        counts[kind] += 1
        code = block.code.get_text()
        # Readers paste the displayed code into a .py file, including Pyodide examples.
        compile(code, name, "exec")
        if kind == "snippet":
            continue
        # A previous example must not supply a missing name from the shared interpreter.
        module = symtable.symtable(code, name, "exec")
        known = set(dir(builtins)) | {"__name__"}
        if kind == "recording":
            known.add("__file__")
        known.update(s.get_name() for s in module.get_symbols() if s.is_assigned() or s.is_imported())
        scopes = [module]
        while scopes:
            scope = scopes.pop()
            missing = {s.get_name() for s in scope.get_symbols() if s.is_global() and s.is_referenced()} - known
            assert not missing, (name, missing, code[:80])
            scopes.extend(scope.get_children())


def check_exports(base, pages, links):
    directory = (SITE / "llms.txt").read_text()
    files = sorted((SITE / "markdown").rglob("*.md"))
    assert len(files) == len(pages)
    assert (SITE / "llms-full.txt").read_text() == "\n".join(file.read_text() for file in files)
    fences = re.compile(r"^( *)```(?:python|\{\.python[^}]*\})\n(.*?)^\1```", re.M | re.S)

    def samples(text):
        return [textwrap.dedent(code).strip() for _, code in fences.findall(text)]

    for file in files:
        path = file.relative_to(SITE)
        url = base + path.as_posix()
        assert directory.count(f"]({url})") == 1, path
        text = file.read_text()
        assert text.startswith("# ") and '=== "' not in text, path
        if path.as_posix() != "markdown/community/updates.md":
            assert samples(text) == samples((SITE.parent / path).read_text()), path
        prose = re.sub(r"^ *```.*?^ *```", "", text, flags=re.M | re.S)
        for href in re.findall(r"\]\(([^)\s]+)\)", prose):
            target = urljoin(url, href)
            if target.startswith(base):
                dest = urlsplit(target.removeprefix(base))
                links.add((str(path), dest.path, dest.fragment))
    print(f"Checked {len(files)} Markdown exports, Python samples and agent index entries")


def main():
    pages = manual.canonical_pages(SITE)
    assert pages, "Run python docs/build.py first"
    agent_notes = json.loads((DOCS / "agent.json").read_text())
    sources = record.examples()
    sources["websockets"] = manual.echo(DOCS / "content")
    captures = json.loads(record.OUTPUT.read_text())
    recorded = set()
    ids = {}
    links = set()
    routes = {}
    examples = Counter()
    base = BeautifulSoup((SITE / "index.html").read_bytes(), "html.parser").select_one('link[rel="canonical"]')["href"]
    assert base.startswith("https://") and base.endswith("/")
    titles, descriptions, urls = set(), set(), set()
    for file in pages:
        name = file.relative_to(SITE).as_posix()
        page = BeautifulSoup(file.read_text(), "html.parser")
        url = base + name.removesuffix("index.html")
        route = name.removesuffix("index.html").rstrip("/")
        if route in agent_notes:
            note = page.select_one("#page-actions [data-agent]")["data-agent"]
            assert note == agent_notes[route] and 0 < len(note) <= 400, name
        title, description = check_search(page, name, url, base)
        assert title not in titles and description not in descriptions, name
        titles.add(title)
        descriptions.add(description)
        urls.add(url)
        ids[file] = {node["id"] for node in page.select("[id]")}
        routes[url] = {urljoin(url, a["href"]).split("#")[0].split("?")[0] for a in page.select("a[href]")}
        if name == "community/updates/index.html":
            check_history(page)
        elif name == "cookbook/index.html":
            cards = page.select("#recipes li a[data-icon]")
            assert len(cards) == 28
            for card in cards:
                recipe = BeautifulSoup((file.parent / card["href"] / "index.html").read_text(), "html.parser")
                mode = {"Run live": ".play", "Replay": '[class*="record-"]'}[card.code.get_text()]
                assert recipe.select_one(f"article .language-python{mode}"), card["href"]
                assert not recipe.select_one(f"article .language-python:not({mode})"), card["href"]
        elif name == "index.html":
            for sample in page.select(".sample"):
                snippet = sample.pre.get_text()
                assert snippet == sample.button["data-copy"] == sources[sample.get("data-recording", sample.get("data-live"))]
        data = page.select_one("script#recordings")
        if data:
            metadata = json.loads(data.string)
            assert metadata["packages"] == captures["packages"]
            for key, example in metadata["examples"].items():
                assert captures["examples"][key] == example
                if name != "index.html":
                    block = page.select_one(f".record-{key} pre code")
                    assert block and block.get_text().rstrip() == sources[key], name
                    recorded.add(key)
        check_commands(page, name)
        for node in page.select("[href], [src]"):
            href = node.get("href", node.get("src"))
            url = urlsplit(urljoin("https://preview.invalid/" + name, href))
            if url.netloc != "preview.invalid":
                continue
            links.add((name, unquote(url.path[1:]), unquote(url.fragment)))
        check_examples(page, name, examples)
        if name.startswith(("guide/", "user/")):
            steps = page.select("article #next-steps + ul a")
            assert len(steps) >= 2 and any("/api/" in a["href"] for a in steps), name
        if name != "index.html":
            assert page.select_one(".md-sidebar--primary a.md-nav__link--active") and page.select_one(".md-path"), name
    assert all(examples[k] for k in ("play", "download", "snippet", "recording"))
    print(f"Checked Python example types {dict(examples)}")
    assert recorded == set(captures["examples"]), set(captures["examples"]) ^ recorded
    print(f"Checked {len(recorded)} native recordings against the displayed examples")
    sitemap = [loc.text for loc in ET.parse(SITE / "sitemap.xml").iterfind(".//{*}loc")]
    assert set(sitemap) == urls and len(sitemap) == len(urls), set(sitemap) ^ urls
    index = json.loads((SITE / "search.json").read_text())
    indexed = {base + item["location"].split("#")[0] for item in index["items"]}
    assert indexed == urls, indexed ^ urls
    # A sitemap alone cannot tell us whether readers can reach a page without JavaScript.
    reachable = {base}
    pending = [base]
    while pending:
        for target in (routes[pending.pop()] & urls) - reachable:
            reachable.add(target)
            pending.append(target)
    assert reachable == urls, f"No HTML links from home to {urls - reachable}"
    check_exports(base, pages, links)
    image = (SITE / "assets/share.png").read_bytes()
    assert image[:8] == b"\x89PNG\r\n\x1a\n" and image[16:24] == (1200).to_bytes(4) + (630).to_bytes(4)
    missing = (SITE / "404.html").read_text()
    assert 'content="noindex"' in missing and "__md_analytics" not in missing
    prefix = urlsplit(os.getenv("READTHEDOCS_CANONICAL_URL") or base).path.rstrip("/")
    assert f'href="{prefix}/user/quickstart/"' in missing
    print(f"Checked {len(urls)} canonical URLs, titles, descriptions and sitemap entries")
    # Each Python hint ends with its guide URL. These links only appear after interaction.
    hints = (SITE / "assets/examples.js").read_text()
    destinations = re.findall(r'^\s*\[/.+,"([^"]+)"\],?$', hints, re.M)
    assert destinations, "Missing code hints"
    for href in destinations:
        path, _, fragment = href.partition("#")
        assert base + path in urls, href
        links.add(("examples.js", path, fragment))
    readme = (DOCS.parent / "README.md").read_text()
    for path in re.findall(r"\]\(https://niquests\.readthedocs\.io/en/latest/([^)]*)\)", readme):
        target = urlsplit(path)
        assert base + target.path in urls, path
        links.add(("README.md", target.path, target.fragment))
    for file in SITE.rglob("*.html"):
        if file in ids or file.name == "404.html":
            continue
        legacy = BeautifulSoup(file.read_text(), "html.parser")
        assert legacy.select_one("meta[name=robots][content=noindex]"), file
        route = file.relative_to(SITE).as_posix()
        destination, _, fragment = urljoin(base + route, legacy.a["href"]).partition("#")
        if fragment:
            links.add((route, destination.removeprefix(base), fragment))
        assert destination in urls and legacy.select_one('link[rel="canonical"]')["href"] == destination, route
    for name, targets in json.loads((DOCS / "redirects.json").read_text()).items():
        assert (SITE / (name + ".html")).exists(), name
        for target in targets.values():
            path, _, fragment = target.partition("#")
            links.add((name, path, fragment))
    for name, mapping in json.loads((DOCS / "fragments.json").read_text()).items():
        old = SITE / name / "index.html"
        assert old in ids
        for anchor, target in mapping.items():
            path, _, fragment = target.partition("#")
            assert anchor not in ids[old] and (fragment or anchor) in ids[SITE / path / "index.html"], (name, anchor)
    inventory = (SITE / "objects.inv").read_bytes()
    assert inventory.startswith(b"# Sphinx inventory version 2\n")
    objects = {}
    for line in zlib.decompress(inventory.split(b"\n", 4)[4]).decode().splitlines():
        name, role, _, href, _ = line.split(" ", 4)
        path, _, fragment = href.partition("#")
        assert SITE / path / "index.html" in ids, (name, href)
        links.add(("objects.inv", path, fragment))
        objects[name, role] = href
    assert objects["niquests.sessions.Session", "py:class"] == objects["niquests.Session", "py:class"]
    assert objects["verification", "std:label"] == "guide/certificates/#tls-certificate-verification"
    print(f"Checked {len(objects)} intersphinx entries")
    for name, path, fragment in sorted(links):
        target = SITE / path
        if target.is_dir():
            target = target / "index.html"
        assert target.is_file(), f"{name} links to missing {path}"
        if fragment and target in ids:
            assert fragment in ids[target], f"{name} links to missing {path}#{fragment}"
    api = json.loads((SITE / "api.json").read_text())
    previews = json.loads((SITE / "previews.json").read_text())
    assert previews and all(api["symbols"][key]["href"] == value[0] for key, value in previews.items())
    known = set().union(*ids.values())
    assert set(api["symbols"]) <= known, set(api["symbols"]) - known
    for symbol, entry in api["symbols"].items():
        signature = entry.get("signature", "")
        assert not re.search(r"\w\n +\w", signature) and " at 0x" not in signature, (symbol, signature)
        path, fragment = entry["href"].split("#")
        assert fragment == symbol and fragment in ids[SITE / path / "index.html"], symbol
    assert (SITE / "wheels" / f"niquests-{api['version']}-py3-none-any.whl").is_file()
    skills = DOCS.parent / "skills"
    expected = {
        path.relative_to(skills).as_posix(): path.read_bytes()
        for path in (skills / "niquests").rglob("*")
        if path.suffix in {".md", ".yaml"}
    }
    entry = expected["niquests/SKILL.md"].decode()
    references = {"niquests/" + path for path in re.findall(r"\]\((references/[^)]+\.md)\)", entry)}
    assert references and references == {
        name for name in expected if name.startswith("niquests/references/") and name.endswith(".md")
    }
    for path in references:
        for code in re.findall(r"^```python\n(.*?)^```$", expected[path].decode(), re.M | re.S):
            compile(code, path, "exec")
    with zipfile.ZipFile(SITE / "niquests-skill.zip") as archive:
        assert {name: archive.read(name) for name in archive.namelist()} == expected
    with tarfile.open(SITE / "niquests-skill.tar.gz") as tar:
        assert {entry.name: tar.extractfile(entry).read() for entry in tar} == expected
    with zipfile.ZipFile(SITE / "niquests-cookbook.zip") as archive:
        recipes = [name for name in archive.namelist() if name.endswith(".py")]
        assert len(recipes) == 47
        assert sum(name.startswith("cookbook/") and name.endswith(".md") for name in archive.namelist()) == 28
        for recipe in recipes:
            compile(archive.read(recipe), recipe, "exec")
    print(f"Checked {len(pages)} pages, {len(api['symbols'])} API symbols and {examples['play']} runnable examples")


if __name__ == "__main__":
    main()
