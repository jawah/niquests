"""Exercise the built documentation in Chromium. Pass --live to include public Pyodide examples."""

from __future__ import annotations

import argparse
import ast
import itertools
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import manual
import recipes
from bs4 import BeautifulSoup
from playwright.sync_api import expect, sync_playwright

SITE = Path(__file__).parent.resolve() / "_build/zensical"


def visit(page, root, route):
    response = page.goto(root + route)
    assert response and response.ok, route


def check_wheel(page):
    # Programmatic scrollTo still works when WebKit stops handling user input.
    page.mouse.move(page.viewport_size["width"] // 2, 300)
    page.mouse.wheel(0, 320)
    page.wait_for_function("scrollY > 0")
    page.mouse.wheel(0, -320)
    page.wait_for_function("scrollY === 0")


def check_scrolling(page, root):
    viewport = page.viewport_size
    page.set_viewport_size({"width": 2210, "height": 870})
    visit(page, root, "user/install/")
    page.locator("header .brand").click()
    page.wait_for_url(root)
    check_wheel(page)
    page.set_viewport_size(viewport)


def check_pages(page, root):
    files = manual.canonical_pages(SITE)
    for file in files:
        route = file.relative_to(SITE).as_posix().removesuffix("index.html")
        visit(page, root, route)
        page.evaluate("document.fonts.ready")
        if route:
            expect(page.locator(".md-sidebar--primary a.md-nav__link--active").first).to_be_visible()
            expect(page.locator(".md-path")).to_be_visible()
        assert not page.locator(".snippet-actions:has(+ .snippet) [data-tool=save]").count(), route
        # Check inactive tabs too. Exactly one action should match each runnable example.
        missing = page.locator('article .language-python:is(.play,[class*="record-"])').evaluate_all("""blocks =>
            blocks.filter(block => {
                if (block.matches(".first-run")) return !block.nextElementSibling?.querySelector(".run");
                const actions = block.previousElementSibling;
                return actions?.querySelectorAll(".try,.watch").length !== 1 ||
                    !actions.querySelector(block.matches(".play") ? ".try" : ".watch");
            }).map(el => el.className)""")
        assert not missing, (route, missing)
        assert not page.locator("article a[data-icon]:not(:has(.guide-icon))").count(), route
        for width in [320, 390, 768, 1024, 1440, 3440]:
            page.set_viewport_size({"width": width, "height": 920})
            if route == "agents/":
                # The theme repositions the active tab underline after the resize.
                page.wait_for_function("""() => {
                    const tabs = document.querySelector(".tabbed-set:has(.example-prompt)>.tabbed-labels");
                    return tabs && tabs.scrollWidth <= tabs.clientWidth;
                }""")
            result = page.evaluate("""() => {
              const bad=[];
              if (document.documentElement.scrollWidth>innerWidth) bad.push("page");
              for (const el of document.querySelectorAll(
                ".md-header__inner,.project-facts,.lab-top,.lab-choices,.lab-tabs,.snippet-actions,.package-command,.page-tools,.symbol-search,"+
                ".release-controls,.guide-list,.experiment,.tool-controls,.builder-options,.architecture,"+
                ".catalog-filter,#recipes a[data-icon],.extension-grid,.diagram-controls,.diagram-stage,"+
                ".code-map li,.test-fields,.test-builder .choices,.test-preview code,"+
                ".migration-tools,.client-picker,.migration-actions,"+
                ".speed,.speed-chart,.speed-line,.built-in,#scheduling,.schedule-buttons,.streams,.api-parameters,.api-param,"+
                ".topic-tabs,.destinations,.patch pre,.connection,.session-pair>div,.network-view b,.topic .sample>pre,"+
                ".home-row,#skill-install .tabbed-labels,.agent-options,.skill-target,#skill-install pre>code"
              )) {
                if (!el.offsetWidth) continue;
                if (el.scrollWidth>el.clientWidth+3) bad.push(el.className);
                if (!el.matches(".lab-top,.snippet-actions")) continue;
                const tabs=el.closest(".code-stack")?.querySelector(".tabbed-labels");
                const first=[...el.querySelectorAll("button")].find(b=>b.offsetWidth);
                if (tabs && first && first.getBoundingClientRect().left<tabs.getBoundingClientRect().right-1)
                  bad.push("toolbar overlap");
              }
              return bad;
            }""")
            assert not result, (route, width, result)
            if width == 390:
                contents = page.locator(".contents-toggle")
                if page.locator(".md-sidebar--secondary[hidden]").count():
                    expect(contents).to_be_hidden()
                elif route == "user/quickstart/":
                    contents.click()
                    expect(page.locator("#section-links a").first).to_be_visible()
                    page.keyboard.press("Escape")
                    expect(page.locator("#section-links")).to_be_hidden()
            if route in {"user/quickstart/", "tools/curl/", "api/functions/"}:
                toggle = page.locator(".more-tools")
                menu = page.locator("#page-actions")
                toggle.click()
                expect(menu.locator(":scope > *")).to_have_count(3)
                # Check the whole menu, including the edges of the last action.
                assert menu.evaluate("""menu => {
                    const nav = menu.closest(".md-path");
                    if (nav.scrollHeight > nav.clientHeight || nav.scrollWidth > nav.clientWidth) return false;
                    const trigger = menu.parentElement.getBoundingClientRect();
                    const bounds = menu.getBoundingClientRect();
                    if (bounds.top < trigger.bottom || Math.abs(bounds.right - trigger.right) > 1) return false;
                    return [...menu.children].every(el => {
                        const b = el.getBoundingClientRect();
                        return [b.left+5,b.right-5].every(x => [b.top+5,b.bottom-5].every(y =>
                            el.contains(document.elementFromPoint(x,y))));
                    });
                }"""), (route, width)
                page.keyboard.press("Tab")
                expect(menu.locator("[data-agent]")).to_be_focused()
                page.keyboard.press("Escape")
                expect(menu).to_be_hidden()
                expect(toggle).to_be_focused()
                toggle.click()
                menu.locator("[data-link]").click()
                expect(menu).to_be_hidden()
                assert page.evaluate("navigator.clipboard.readText()") == page.url
    page.set_viewport_size({"width": 1440, "height": 920})
    print(f"Checked {len(files)} pages at six widths", flush=True)


def check_agent_copy(page, root):
    for path, key in [
        ("api/sessions/#niquests.AsyncSession.get", "stream: bool"),
        ("guide/multiplexing/", "session.gather"),
        ("api/sessions/#niquests.Session--resolver", "resolver: ResolverType | None = None"),
    ]:
        route, _, anchor = path.partition("#")
        visit(page, root, route + "?private=omit-me" + ("#" + anchor if anchor else ""))
        if anchor:
            # The page menu lives in the breadcrumb. Scrolling dismisses an open menu.
            page.evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
            page.wait_for_function("scrollY === 0")
        page.locator(".more-tools").click()
        page.locator("#page-actions [data-agent]").click()
        page.wait_for_function("async () => (await navigator.clipboard.readText()).startsWith('Niquests ')")
        text = page.evaluate("navigator.clipboard.readText()")
        assert key in text and "omit-me" not in text and text.endswith(path), text
        assert "AsyncSession.post" not in text and len(text) < 1500
        if "--" in anchor:
            assert "hosts=" in text and "Type reference" not in text and "Read the guide" not in text
        source = (SITE / "markdown" / (route.rstrip("/") + ".md")).read_text()
        page.locator("[data-copy-page]").click()
        page.wait_for_function("async expected => await navigator.clipboard.readText() === expected", arg=source)
    print("Checked compact agent notes, API signatures and full Markdown copying", flush=True)


def check_navigation(page, root):
    visit(page, root, "user/quickstart/")
    stars = page.locator(".repo-stars")
    expect(stars).to_have_attribute("href", "https://github.com/jawah/niquests/stargazers")
    assert int(stars.inner_text().replace(",", "")) > 0
    for width in (1105, 1185, 1220, 1393, 1440):
        page.set_viewport_size({"width": width, "height": 920})
        expect(stars).to_be_visible()
        assert page.locator(".md-header__inner").evaluate("el => el.scrollWidth <= el.clientWidth"), width
    sidebar = page.locator(".md-sidebar--primary")
    sidebar.get_by_text("Playground", exact=True).first.click()
    page.wait_for_url(root + "playground/")
    expect(sidebar.locator("a.md-nav__link--active")).to_have_text("Playground")
    expect(page.locator(".md-path")).to_be_visible()
    editor = page.locator(".lab textarea")
    editor.fill("# keep this draft")
    screen = page.locator(".full-editor")
    toggle = page.locator("[data-tool=fullscreen]")
    toggle.click()
    expect(screen).to_be_visible()
    expect(screen.locator("textarea")).to_have_value("# keep this draft")
    page.keyboard.press("Escape")
    expect(screen).to_be_hidden()
    expect(toggle).to_be_focused()
    expect(editor).to_have_value("# keep this draft")
    toggle.click()
    toggle.click()
    expect(screen).to_be_hidden()
    expect(editor).to_have_value("# keep this draft")
    visit(page, root, "guide/async/")
    page.locator("#next-steps + ul a[href*='multiplexing']").click()
    page.wait_for_url(root + "guide/multiplexing/")
    page.set_viewport_size({"width": 1440, "height": 620})
    visit(page, root, "guide/dns/")
    page.evaluate("document.fonts.ready")
    tree = sidebar.locator(".md-sidebar__scrollwrap")
    link = tree.get_by_text("Happy Eyeballs", exact=True).last
    link.evaluate("el => el.scrollIntoView({block:'center', behavior:'instant'})")
    top = tree.evaluate("el => el.scrollTop")
    assert top > 0
    page.add_init_script("""if (location.pathname.endsWith("/guide/happy-eyeballs/")) {
        document.addEventListener("DOMContentLoaded", () => requestAnimationFrame(() => {
            window.firstSidebarTop = document.querySelector(".md-sidebar--primary .md-sidebar__scrollwrap").scrollTop;
        }));
    }""")
    link.click()
    page.wait_for_url(root + "guide/happy-eyeballs/")
    page.wait_for_function("window.firstSidebarTop !== undefined")
    assert abs(page.evaluate("window.firstSidebarTop") - top) <= 2
    page.wait_for_function(
        "top => Math.abs(document.querySelector('.md-sidebar--primary .md-sidebar__scrollwrap').scrollTop - top) <= 2",
        arg=top,
    )
    page.set_viewport_size({"width": 1440, "height": 920})
    visit(page, root, "user/install/#dependencies")
    # A first-row grid item once intercepted pointer events over qh3.
    qh3 = page.locator('#dependency-tree a[href*="/qh3/"]')
    qh3.hover()
    expect(page.locator("#dependency-tree a:hover strong")).to_have_text("qh3")
    moves = json.loads(Path(__file__).with_name("fragments.json").read_text())
    for old, targets in moves.items():
        for heading, new in targets.items():
            path, _, fragment = new.partition("#")
            page.goto(root + (old + "/" if old else "") + "?from=bookmark#" + heading, wait_until="commit")
            page.wait_for_url(root + path + "/?from=bookmark#" + (fragment or heading))
            expect(page.locator(":target")).to_be_visible()
    # Keep old bookmarks and the links in warnings from released clients working.
    for old, new in [
        ("user/advanced.html#client-certificates", "guide/mtls/#client-certificates"),
        ("user/advanced.html#ocsp-or-certificate-revocation", "guide/revocation/#ocsp-and-certificate-revocation"),
        ("user/quickstart.html#scale-your-session-pool", "guide/pooling/#scale-your-session-pool"),
    ]:
        page.goto(root + old, wait_until="commit")
        page.wait_for_url(root + new)
        expect(page.locator(":target")).to_be_visible()
    print("Checked Playground navigation, fullscreen, learning paths and old bookmarks", flush=True)


def check_migration(page, root):
    visit(page, root, "dev/migrate/")
    active = page.locator(".migration-path:visible")
    expect(active).to_have_id("requests")
    picker = page.locator(".client-picker")
    assert picker.locator("img").evaluate_all("imgs => imgs.length === 3 && imgs.every(img => img.naturalWidth)")
    preview = page.locator("[data-migrate-preview]")
    preview.click()
    prompt = page.locator("#migration-prompt")
    expect(prompt).to_be_visible()
    for client, keyword in [("httpx", "follow_redirects"), ("aiohttp", "TCPConnector"), ("requests", "HTTPAdapter")]:
        picker.locator("#pick-" + client).click()
        expect(active).to_have_id(client)
        expect(picker.locator("[aria-selected=true]")).to_have_id("pick-" + client)
        links = page.locator("#section-links a:visible")
        assert links.evaluate_all("""links => links.length > 0 && links.every(link =>
            document.getElementById(link.hash.slice(1)).closest(".migration-path")?.hidden === false)""")
        expect(prompt).to_contain_text(keyword)
        assert page.locator("#page-actions [data-agent]").get_attribute("data-copy") == prompt.text_content()
        page.locator("[data-migrate-copy]").click()
        page.wait_for_function("async text => await navigator.clipboard.readText() === text", arg=prompt.text_content())
        assert prompt.text_content().endswith("/dev/migrate/#" + client)
    preview.click()
    page.go_back()
    expect(active).to_have_id("aiohttp")
    page.set_viewport_size({"width": 320, "height": 700})
    page.locator(".contents-toggle").press("Enter")
    expect(page.locator("#section-links a:visible").first).to_be_focused()
    page.keyboard.press("Escape")
    picker.locator("#pick-aiohttp").press("ArrowLeft")
    expect(active).to_have_id("httpx")
    for old, anchor in [("dev/httpx/?from=bookmark", "httpx"), ("dev/httpx.html?from=bookmark#timeouts", "timeouts")]:
        page.goto(root + old, wait_until="commit")
        page.wait_for_url(root + "dev/migrate/?from=bookmark#" + anchor)
        expect(active).to_have_id("httpx")
        expect(picker if anchor == "httpx" else page.locator("#timeouts")).to_be_in_viewport()
    page.set_viewport_size({"width": 1440, "height": 920})
    for client in ("HTTPX", "aiohttp", "Requests"):
        picker.locator("#pick-" + client.lower()).click()
        pairs = active.locator(".tabbed-set")
        # Every migration listing has the original example on the left and Niquests on the right.
        assert pairs.count() and active.locator(".language-python").count() == 2 * pairs.count()
        expect(pairs.locator(".snippet-actions strong:visible")).to_have_text([client, "Niquests"] * pairs.count())
        assert pairs.evaluate_all("""pairs => pairs.every(pair => {
            const [before, after] = [...pair.querySelectorAll(".code-stack")].map(el => el.getBoundingClientRect());
            return before.right < after.left && Math.abs(before.top - after.top) < 1;
        })""")
        page.set_viewport_size({"width": 320, "height": 760})
        first = pairs.first
        labels = first.locator(".tabbed-labels label")
        labels.first.click()
        expect(first.locator(".tabbed-block:visible")).to_have_count(1)
        first.locator(".watch:visible").click()
        expect(first.locator(".tape-heading:visible")).to_contain_text(client)
        first.locator(".close-tape:visible").click()
        labels.last.click()
        first.locator(".try:visible").click()
        expect(first.locator(".lab textarea")).to_be_visible()
        assert first.evaluate("""pair => {
            const tabs = pair.querySelector(".tabbed-labels").getBoundingClientRect();
            const tools = pair.querySelector(".lab-tools").getBoundingClientRect();
            return tabs.bottom <= tools.top || tabs.right <= tools.left;
        }""")
        page.set_viewport_size({"width": 1440, "height": 920})
    print("Checked migration comparisons, agent instructions, history and HTTPX bookmarks", flush=True)


def check_extensions(page, root):
    visit(page, root, "")
    expect(page.locator(".extension-grid a")).to_have_count(3)
    link = page.locator(".main-links").get_by_role("link", name="Extensions", exact=True)
    link.click()
    page.wait_for_url(root + "community/extensions/")
    expect(link).to_have_attribute("aria-current", "page")
    catalog = page.locator("#extension-catalog")
    field = catalog.locator("input")
    field.fill("niquests_mock")
    expect(catalog.locator("li:visible")).to_have_count(1)
    expect(catalog.locator("table")).to_be_hidden()
    catalog.locator("select").select_option(label="Patch required")
    expect(catalog.locator("[role=status]")).to_contain_text("No matches")
    catalog.locator("button").click()
    expect(catalog.locator("li:visible")).to_have_count(3)
    expect(catalog.locator("tbody tr:visible")).to_have_count(16)
    field.fill("mock")
    catalog.locator("select").select_option(label="Patch required")
    catalog.locator("tbody tr:visible a").click()
    page.wait_for_url(root + "extensions/requests/#requests-mock")
    expect(link).to_have_attribute("aria-current", "location")
    example = page.locator("#requests-mock ~ details").first
    example.locator("summary").click()
    expect(example.locator(".snippet")).to_be_visible()
    page.goto(root + "community/extensions.html#niquests-cache", wait_until="commit")
    page.wait_for_url(root + "extensions/cache/#niquests-cache")
    print("Checked extension discovery, filters, migration notes and bookmarks", flush=True)


def check_diagrams(page, root):
    for guide in ["pooling", "multiplexing", "happy-eyeballs", "backends", "streaming"]:
        visit(page, root, f"guide/{guide}/")
        chart = page.locator(".guide-diagram.ready")
        expect(chart).to_be_visible()
        for button in chart.locator("button").all():
            button.click()
            expect(button).to_have_attribute("aria-pressed", "true")
            expect(chart.locator("li:visible strong")).to_have_text(button.inner_text())
            expect(chart.locator(".diagram-stage")).to_be_visible()
            if guide == "multiplexing":
                recorded = json.loads(page.locator("script#recordings").text_content())
                run = recorded["examples"]["multiplexing"]["comparison"][button.inner_text().lower()]
                expect(chart.locator(".diagram-timeline b")).to_have_text(
                    [f"{path} · {end} ms" for path, (_, end) in run.items()]
                )
    chart.locator("input").press("End")
    expect(chart.locator("output")).to_contain_text("8 KiB retained")
    chart.get_by_role("button", name="Buffered").click()
    expect(chart.locator("output")).to_contain_text("64 KiB retained")
    print("Checked five guide diagrams and the download slider", flush=True)


def check_skill(page, root):
    visit(page, root, "agents/")
    installer = page.locator("#skill-install")
    tabs = installer.locator(".tabbed-labels label")
    for agent, directory in [("Codex", ".agents"), ("Claude Code", ".claude"), ("OpenCode", ".opencode")]:
        installer.get_by_role("button", name=agent).click()
        folder = directory + "/skills"
        expect(installer.locator(".skill-target code")).to_have_text(folder + "/niquests/SKILL.md")
        for system in ("macOS", "Linux", "Windows"):
            tabs.filter(has_text=system).click()
            installer.get_by_role("button", name="Copy install command").click()
            command = page.evaluate("navigator.clipboard.readText()")
            assert command == installer.locator("pre>code:visible").text_content()
            assert len(command.splitlines()) == 1 and command.endswith(folder)
            if system == "Windows":
                assert "Expand-Archive" in command and root + "niquests-skill.zip" in command
            else:
                assert command.startswith(f"mkdir -p {folder} && curl ") and root + "niquests-skill.tar.gz" in command
    prompts = page.locator(".tabbed-set:has(.example-prompt)")
    for name in ("Multiplexing", "Async", "Security", "Migrate"):
        prompts.locator(".tabbed-labels label").filter(has_text=name).click()
        prompts.get_by_role("button", name="Copy prompt").click()
        assert page.evaluate("navigator.clipboard.readText()") == prompts.locator("blockquote:visible p").text_content()
    print("Checked nine skill install commands and four task prompts", flush=True)


def check_contributing(page, root):
    page.set_viewport_size({"width": 1440, "height": 920})
    visit(page, root, "")
    section = "dev/contributing/"
    nav = page.locator(".main-links").get_by_role("link", name="Contribute", exact=True)
    nav.click()
    page.wait_for_url(root + section)
    expect(nav).to_have_attribute("aria-current", "page")
    tabs = page.locator(".tabbed-set.terminal")
    expect(tabs).to_have_count(2)
    tabs.first.get_by_text("PowerShell", exact=True).click()
    expect(tabs.last.locator("code:visible")).to_contain_text("cmd.exe /d /c")
    tabs.last.locator(".command-copy").click()
    assert page.evaluate("navigator.clipboard.readText()") == tabs.last.locator("code:visible").inner_text().strip()

    page.get_by_role("link", name="find the implementation and its tests").click()
    page.wait_for_url(root + "tools/architecture/#code-map")
    expect(nav).to_have_attribute("aria-current", "location")
    source = page.locator(".code-map")
    query = source.get_by_role("searchbox")
    query.fill("test_websocket.py")
    expect(source.locator("li:visible")).to_have_count(1)
    source.get_by_role("button", name="Reset").click()
    expect(source.locator("li:visible")).to_have_count(len(manual.TEST_AREAS))
    source.get_by_role("link", name="WebSockets", exact=True).click()
    page.wait_for_url(root + section + "running-tests/?target=websocket")
    builder = page.locator(".test-builder")
    command = page.locator(".test-preview code")
    expect(command).to_have_text("nox -s test-3.12 -- tests/test_websocket.py")
    expect(builder.locator("[name=services]")).to_be_hidden()
    builder.locator("[name=python]").select_option("3.11")
    feature = builder.locator("[name=feature]")
    for key in manual.TEST_AREAS:
        if key in {"emscripten", "wasi_async_components"}:
            continue
        feature.select_option(key)
        expect(command).to_have_text(f"nox -s test-3.11 -- tests/test_{key}.py")
    feature.select_option("hooks")
    builder.locator("[name=services]").select_option("shell")
    expect(command).to_have_text("TRAEFIK_HTTPBIN_ENABLE=false nox -s test-3.11 -- tests/test_hooks.py")
    page.locator(".test-preview .command-copy").click()
    assert page.evaluate("navigator.clipboard.readText()") == command.inner_text()
    builder.get_by_role("button", name="Full suite").click()
    expect(command).to_have_text("nox -s test-3.11")
    builder.get_by_role("button", name="Special runs").click()
    expect(command).to_have_text("nox -s revocation")
    builder.locator("[name=special]").select_option("emscripten(chrome)")
    expect(command).to_have_text('nox -s "emscripten(chrome)"')
    for key, session in [("emscripten", '"emscripten(node)"'), ("wasi_async_components", "wasi")]:
        visit(page, root, section + "running-tests/?target=" + key)
        expect(command).to_have_text("nox -s " + session)
    page.goto(root + section + "#code-review", wait_until="commit")
    page.wait_for_url(root + section + "pull-requests/#code-review")
    print("Checked the contributor guide, source map, test commands and legacy bookmarks", flush=True)


def check_feature_cloud(page, root):
    page.mouse.move(1, 1)
    page.emulate_media(reduced_motion="reduce")
    visit(page, root, "")
    cloud = page.locator(".feature-cloud")
    cards = cloud.locator("a:visible")
    links = cloud.locator("a").evaluate_all("links => links.map(link => link.href)")
    assert len(links) == len(set(links)) == 21
    facts = page.locator(".project-facts")
    hint = facts.get_by_role("tooltip")
    expect(facts.locator("a > span:not([role])")).to_have_text(
        ["Monthly PyPI downloads", "Median issue resolution", "First 3.x release"]
    )
    for width, height in [(320, 640), (390, 844), (820, 1024), (1440, 900), (2336, 1080), (2560, 1440), (3440, 1440)]:
        page.set_viewport_size({"width": width, "height": height})
        page.evaluate("document.fonts.ready")
        page.wait_for_function(
            """() => Boolean(document.querySelector(".demo + .project-facts")) ===
                matchMedia("(max-width:48em), (min-width:146rem)").matches"""
        )
        bar = page.locator(".demo .lab-top")
        assert bar.locator(".run").evaluate("el => el.getBoundingClientRect().bottom <= innerHeight"), width
        if width >= 1440:
            assert bar.evaluate("""el => {
                const controls = el.querySelectorAll("strong,.lab-tabs,.lab-modes,.run");
                const centers = [...controls].map(e => e.getBoundingClientRect()).map(r => r.y + r.height / 2);
                return Math.max(...centers) - Math.min(...centers) < 2;
            }"""), width
    for width, count in [(1440, 7), (390, 4), (768, 6), (1024, 7)]:
        page.mouse.move(1, 1)
        page.set_viewport_size({"width": width, "height": 920})
        expect(cards).to_have_count(count)
        # All features must remain in the rotation, including after widening a compact grid.
        expect(cloud.locator(".feature-slot:visible a")).to_have_count(21)
        assert not cloud.evaluate("el => el.getAnimations({subtree:true}).length")
        for link in facts.locator("a").all():
            link.hover()
            expect(hint).to_be_visible()
            expect(link).to_have_attribute("aria-describedby", hint.get_attribute("id"))
            assert hint.evaluate("""el => {
                const box = el.getBoundingClientRect();
                return box.left >= 0 && box.right <= innerWidth && box.bottom <= innerHeight &&
                    box.top >= document.querySelector(".md-header").getBoundingClientRect().bottom;
            }"""), width
            page.keyboard.press("Escape")
            expect(hint).to_be_hidden()

    page.mouse.move(1, 1)
    facts.locator("a").first.focus()
    page.keyboard.press("Tab")
    expect(facts.locator("#resolution-tip")).to_be_visible()
    page.keyboard.press("Escape")
    expect(hint).to_be_hidden()
    page.emulate_media(reduced_motion="no-preference")
    page.wait_for_selector(".feature-slot a:not(:first-child):visible")
    cloud.hover()
    expect(cloud.locator("a:not(:first-child):visible")).to_have_count(1)
    expect(cards).to_have_count(7)
    cards.first.hover()
    hint = cloud.get_by_role("tooltip")
    expect(hint).to_be_visible()
    expect(cards.first).to_have_attribute("aria-describedby", hint.get_attribute("id"))
    page.keyboard.press("Escape")
    expect(hint).to_be_hidden()
    page.mouse.move(1, 1)
    cards.first.focus()
    page.keyboard.press("Tab")
    expect(cards.nth(1)).to_be_focused()
    expect(hint).to_be_visible()
    assert not cloud.evaluate("el => el.classList.contains('rotating')")
    page.set_viewport_size({"width": 1440, "height": 920})
    print("Checked automatic feature rotation, responsive layouts, keyboard hints and reduced motion", flush=True)


def check_throughput(page, root):
    visit(page, root, "")
    chart = page.locator(".speed-chart")
    durations = [450, 1458, 1877]
    expect(chart.locator(".speed-line strong")).to_have_text(["Niquests", "aiohttp", "HTTPX"])
    assert chart.locator(".speed-line").evaluate_all("rows => rows.map(row => Number(row.dataset.duration))") == durations
    rates = [f"{1_000_000 / ms:,.0f} req/s" for ms in durations]
    expect(chart.locator(".speed-line b")).to_have_text(rates)
    expect(chart.get_by_role("link", name="Benchmark script")).to_have_attribute(
        "href", "https://gist.github.com/Ousret/9e99b07e66eec48ccea5811775ec116d"
    )
    replay = chart.locator(".speed-replay")
    progress = chart.locator(".speed-simulation")
    chart.scroll_into_view_if_needed()
    expect(progress).to_be_visible()
    expect(chart.locator(".speed-percent")).to_have_text(["✓ 100%"] * 3)
    expect(progress).to_be_hidden()
    expect(chart.locator(".speed-line b")).to_have_text(rates)
    replay.click()
    expect(progress).to_be_visible()
    replay.click()
    page.emulate_media(reduced_motion="reduce")
    expect(replay).to_be_hidden()
    expect(progress).to_be_hidden()
    expect(chart.locator(".speed-target")).to_be_visible()
    page.emulate_media(reduced_motion="no-preference")
    expect(replay).to_be_visible()
    print("Checked the benchmark replay and reduced-motion results", flush=True)


def check_examples(page, root):
    visit(page, root, "")
    brand = page.locator(".md-header .brand")
    expect(brand.locator("img")).to_be_visible()
    expect(brand.locator("span")).to_be_hidden()
    page.locator(".tool-directory summary").click()
    expect(page.locator(".tool-menu a")).to_have_count(7)
    expect(page.locator('.tool-menu a[href$="tools/session/"]')).to_have_text("Build a session")
    expect(page.locator(".tool-menu")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator(".tool-menu")).to_be_hidden()

    tabs = page.locator(".topic-tabs").get_by_role("tab")
    panel = page.locator(".topics").get_by_role("tabpanel")
    expect(tabs).to_have_count(4)
    page.evaluate("document.fonts.ready")
    for width in (390, 3440, 1440):
        page.set_viewport_size({"width": width, "height": 920})
        tabs.first.focus()
        height = page.locator(".topics").bounding_box()["height"]
        for key, index in [("ArrowLeft", 3), ("ArrowRight", 0), ("ArrowRight", 1), ("ArrowRight", 2), ("Home", 0)]:
            page.keyboard.press(key)
            tab = tabs.nth(index)
            expect(tab).to_be_focused()
            expect(tab).to_have_attribute("aria-selected", "true")
            expect(panel).to_have_attribute("id", tab.get_attribute("aria-controls"))
            assert page.url.endswith(tab.get_attribute("href"))
            assert panel.locator(".connection").bounding_box()["width"] > 200
            assert page.locator(".topics").bounding_box()["height"] == height
    tabs.nth(1).click()
    both = panel.get_by_role("switch")
    code = panel.locator(".sample:visible > pre")
    expect(code).to_contain_text('backend="rtls"')
    both.click()
    expect(both).to_be_checked()
    expect(code).to_contain_text('asyncio.gather( fetch("rtls"), fetch("utls") )')
    assert "disable_http3" not in panel.text_content()
    both.click()
    expect(code).to_contain_text('backend="rtls"')
    page.goto(root + "#example-dns")
    expect(panel).to_have_attribute("id", "example-dns")
    expect(panel.locator(".network-view b")).to_have_text(["httpbingo.org", "Encrypted"])
    page.goto(root + "#topics")
    expect(panel).to_have_attribute("id", "example-multiplexing")
    recorded = json.loads(page.locator("script#recordings").text_content())
    comparison = recorded["examples"]["multiplexing"]["comparison"]
    expect(panel.locator(".schedule b")).to_have_text(
        [f"{comparison[key]['/get'][1]} ms" for key in ("sequential", "multiplexed")]
    )
    replay = panel.locator(".race-again")
    if replay.is_visible():
        replay.click()
    bars = panel.locator(".track i")
    assert bars.nth(1).bounding_box()["x"] > bars.nth(3).bounding_box()["x"]
    with page.expect_download() as job:
        page.locator(".skill [download]").click()
    assert job.value.path().read_bytes() == (SITE / "niquests-skill.zip").read_bytes()

    sample = page.locator(".sample[data-recording=multiplexing]")
    sample.scroll_into_view_if_needed()
    expect(brand.locator("span")).to_be_visible()
    term = sample.locator(".code-term").first
    term.hover()
    expect(page.locator(".code-note")).to_contain_text("Lazy responses")
    term.focus()
    page.keyboard.press("Tab")
    link = page.locator(".code-note a")
    expect(link).to_be_focused()
    expect(link).to_have_attribute("href", root + "guide/multiplexing/")
    page.keyboard.press("Escape")
    expect(term).to_be_focused()
    expect(page.locator(".code-note")).to_be_hidden()
    sample.locator("[data-copy]").click()
    assert page.evaluate("navigator.clipboard.readText()") == sample.locator("pre").first.text_content().rstrip()
    sample.locator(".watch").click()
    tape = sample.locator(".playback")
    tape.locator(".toggle-tape").click()
    expect(tape.locator(".toggle-tape")).to_have_text("Resume")
    tape.locator("input").fill("0")
    expect(tape.locator(".tape-output")).to_have_text("$ python multiplexing.py")
    tape.locator("select").select_option("2")
    tape.locator(".restart-tape").click()
    expect(tape.locator(".tape-output")).to_contain_text("Fast 200 Slow 200", timeout=30000)
    tape.locator(".close-tape").click()
    expect(tape).to_be_hidden()

    for route in ["", "playground/"]:
        visit(page, root, route)
        editor = page.locator("[data-playground] textarea")
        for task, mode in itertools.product(("fetch", "send"), ("sync", "async")):
            page.locator(f".lab-tabs [value={task}]").click()
            page.locator(f".lab-modes [value={mode}]").click()
            compile(editor.input_value(), route + task, "exec")
        page.locator(".lab-tabs [value=fetch]").click()
        editor.fill("# edited")
        page.locator(".lab-tabs [value=send]").click()
        expect(page.locator(".lab-method")).to_have_text("POST")
        sync = page.locator(".lab-modes [value=sync]")
        sync.click()
        assert "niquests.post(" in editor.input_value()
        page.get_by_role("button", name="Asyncio requests", exact=True).click()
        expect(sync).to_be_disabled()
        assert "asyncio.gather(" in editor.input_value()
        compile(editor.input_value(), route + "concurrent", "exec")
        page.locator(".lab-tabs [value=fetch]").click()
        assert "niquests.get(" in editor.input_value()
        page.locator(".lab-modes [value=async]").click()
        expect(editor).to_have_value("# edited")

    count = 0
    for file in manual.canonical_pages(SITE):
        if len(file.relative_to(SITE).parts) != 3:
            continue
        data = BeautifulSoup(file.read_text(), "html.parser").select_one("script#recordings")
        if not data:
            continue
        visit(page, root, file.relative_to(SITE).as_posix().removesuffix("index.html"))
        for key, example in json.loads(data.string)["examples"].items():
            block = page.locator(f".record-{key}")
            hidden_guide = page.locator(f".migration-path[hidden]:has(.record-{key})")
            if hidden_guide.count():
                page.locator("#pick-" + hidden_guide.get_attribute("id")).click()
            if not block.is_visible():
                index = block.evaluate("""el => {
                    const panel = el.closest(".tabbed-block");
                    return [...panel.parentElement.children].indexOf(panel);
                }""")
                page.locator(f".tabbed-set:has(.record-{key}) > .tabbed-labels label").nth(index).click()
            actions = page.locator(f".snippet-actions:has(+ .record-{key})")
            with page.expect_download() as download:
                actions.locator("[data-tool=save]").click()
            assert download.value.suggested_filename == key + ".py"
            assert download.value.path().read_text().rstrip() == block.locator("code").text_content().rstrip(), key
            actions.locator(".watch").click()
            tape = page.locator(f"#replay-{key}")
            # The homepage exercises timed playback. Seek to verify every other transcript.
            tape.locator("input").fill(str(example["duration"]))
            expect(tape.locator(".toggle-tape")).to_have_text("Replay")
            assert tape.locator(".tape-output").text_content().splitlines() == [
                " ".join(["$ python", *example.get("options", []), f"{key}.py", *example.get("args", [])]),
                *(line for _, line in example["lines"]),
            ]
            for width in [320, 390, 1440]:
                page.set_viewport_size({"width": width, "height": 920})
                assert tape.evaluate("el => el.scrollWidth <= el.clientWidth"), (key, width)
            tape.locator(".close-tape").click()
            expect(tape).to_be_hidden()
            count += 1
    assert count
    print(f"Checked navigation, code tips, editor drafts and {count} native recordings", flush=True)


def check_protocols(page, root):
    visit(page, root, "tools/session/")
    source = page.locator(".generated code")
    default = source.text_content()
    assert "with niquests.Session() as session:" in default
    expect(page.locator("[data-reset]")).to_be_disabled()

    def field(name):
        return page.locator(f'#interactive [name="{name}"]')

    def settings(code, async_=False):
        compile(code, "session.py", "exec")
        kind = ast.AsyncWith if async_ else ast.With
        (context,) = (node for node in ast.walk(ast.parse(code)) if isinstance(node, kind))
        call = context.items[0].context_expr
        assert call.func.attr == ("AsyncSession" if async_ else "Session")
        return {arg.arg: ast.literal_eval(arg.value) for arg in call.keywords}

    # Every nonempty set of HTTP versions and IP families, for each client.
    cases = page.evaluate("""() => {
        const samples=[];
        const field=name=>document.querySelector('#interactive [name="'+name+'"]');
        for (const mode of document.querySelectorAll('#interactive .choices button'))
        for (let http=1; http<8; http++)
        for (let ip=1; ip<4; ip++)
        for (const lazy of [false,true]) {
            for (const [i,name] of ["http1","http2","http3"].entries()) field(name).checked=!!(http & 1<<i);
            for (const [i,name] of ["ipv4","ipv6"].entries()) field(name).checked=!!(ip & 1<<i);
            field("multiplexed").checked=lazy;
            mode.click();
            samples.push([mode.value,http,ip,lazy,document.querySelector(".generated code").textContent]);
        }
        return samples;
    }""")
    assert len(cases) == 84
    for mode, http, ip, lazy, code in cases:
        expected = {}
        for mask, keys in [(http, ["http1", "http2", "http3"]), (ip, ["ipv4", "ipv6"])]:
            for i, key in enumerate(keys):
                if not mask & (1 << i):
                    expected["disable_" + key] = True
        if lazy and http != 1:
            expected["multiplexed"] = True
        assert settings(code, mode == "async") == expected
        assert code.count("session.get(") == (2 if "multiplexed" in expected else 1)
        assert ("session.gather()" in code) == ("multiplexed" in expected)
        assert ("await session.gather()" in code) == (mode == "async" and "multiplexed" in expected)

    reset = page.locator("[data-reset]")
    reset.click()
    field("http2").uncheck()
    field("http3").uncheck()
    expect(field("http1")).to_be_disabled()
    expect(field("multiplexed")).to_be_disabled()
    page.locator('[data-section="pools"] summary').click()
    expect(field("keepalive_idle_window")).to_be_hidden()
    field("keepalive_delay").fill("90")
    assert settings(source.text_content()) == {"disable_http2": True, "disable_http3": True, "keepalive_delay": 90}
    page.locator('[data-section="dns"] summary').click()
    field("ipv4").uncheck()
    expect(field("ipv6")).to_be_disabled()
    reset.click()
    page.locator('[data-section="dns"] summary').click()
    field("resolver").select_option("split")
    field("happy_eyeballs").select_option("auto")
    assert settings(source.text_content()) == {
        "resolver": ["system://default?hosts=example.org,*.example.org", "doh+google://"],
        "happy_eyeballs": True,
    }
    field("happy_eyeballs").select_option("custom")
    field("addresses").fill("3")
    page.locator('[data-section="timeouts"] summary').click()
    page.locator('[data-section="pools"] summary').click()
    options = dict(retries=2, pool_connections=8, pool_maxsize=12, keepalive_delay=120.5, keepalive_idle_window=30.5)
    for key, value in options.items():
        field(key).fill(str(value))
    args = settings(source.text_content())
    assert args["happy_eyeballs"] == 3 and options.items() <= args.items()
    field("keepalive").uncheck()
    args = settings(source.text_content())
    assert args["keepalive_delay"] is args["keepalive_idle_window"] is None
    field("pool_connections").fill("0")
    expect(page.locator(".config-error")).to_be_visible()
    expect(page.locator("[data-copy-code]")).to_be_disabled()
    field("pool_connections").fill("8")
    page.locator('button[value="async"]').click()
    field("multiplexed").check()
    field("http3").uncheck()
    expected = source.text_content()
    share = page.locator("[data-share]")
    share.click()
    url = page.evaluate("navigator.clipboard.readText()")
    assert url.startswith(root + "tools/session/?")
    page.goto(url)
    assert source.text_content() == expected
    expect(field("retries")).to_be_visible()
    with page.expect_download() as job:
        page.locator(".generated [data-save]").click()
    assert job.value.suggested_filename == "session.py"
    assert job.value.path().read_text() == expected
    reset.click()
    page.locator('[data-section="dns"] summary').click()
    field("resolver").select_option("custom")
    urls = page.locator("#resolver-urls")
    urls.fill("invalid")
    expect(page.locator(".generated [data-save]")).to_be_disabled()
    urls.fill("doh+cloudflare://\ndoh+google://")
    expect(share).to_be_disabled()
    assert settings(source.text_content()) == {"resolver": ["doh+cloudflare://", "doh+google://"]}
    reset.click()
    assert source.text_content() == default
    print("Checked HTTP and IP combinations, resolver URLs, pools, keep-alive and shared scripts", flush=True)


def check_session_builder(page, root):
    visit(page, root, "tools/session/")
    page.locator(".md-search__button:visible").click()
    search = page.locator('input[name="search"]')
    builder = page.get_by_role("option", name="Build a session")
    for query, section in [(">tls", "tls"), (">protocol", "http"), (">dns", "dns")]:
        search.fill(query)
        expect(builder).to_be_visible()
        assert builder.evaluate("el => el.href") == root + "tools/session/?section=" + section
    search.fill(">session")
    assert builder.evaluate("el => el.href") == root + "tools/session/"
    page.keyboard.press("Escape")
    # Links copied from the old tools used different meanings for "mode".
    for old, expected in [
        ("tls/?mode=utls&version=3&ech=1", ['backend="utls"', "TLSv1_3", "tls_ech_accepted"]),
        ("protocols/?mode=async&http1=0&multiplexed=1", ["AsyncSession", "disable_http1=True", "await session.gather()"]),
    ]:
        page.goto(root + "tools/" + old, wait_until="commit")
        page.wait_for_url(root + "tools/session/?*")
        for part in expected:
            expect(page.locator(".generated code")).to_contain_text(part)
    for section in ("dns", "tls", "timeouts", "pools"):
        visit(page, root, "tools/session/?section=" + section)
        expect(page.locator(".builder-section[open]")).to_have_attribute("data-section", section)
    visit(page, root, "tools/session/")
    panel = page.locator("#interactive")
    code = panel.locator(".generated code")
    default = code.text_content()
    assert "with niquests.Session() as session:" in default
    compile(default, "session.py", "exec")

    def field(name):
        return panel.locator(f'[name="{name}"]')

    panel.locator("button[value=async]").click()
    field("multiplexed").check()
    for title in ("DNS and IP", "TLS and certificates", "Timeouts and retries", "Pools and keep-alive"):
        panel.locator("summary", has_text=title).click()
    field("resolver").select_option("doh+google://")
    field("backend").select_option("rtls")
    field("ech").check()
    field("timeout").select_option("pair")
    field("read").fill("0")
    expect(panel.locator("[data-share]")).to_be_disabled()
    field("read").fill("12")
    field("pool_maxsize").fill("4")
    field("retries").fill("2")
    expected = code.text_content()
    compile(expected, "session.py", "exec")
    assert expected.count("resolver=") == 1
    for part in (
        'resolver="doh+google://"',
        'backend="rtls"',
        "timeout=(3.05, 12)",
        "pool_maxsize=4",
        "retries=2",
        "tls_ech_accepted",
        "await session.gather()",
        "async with niquests.AsyncSession(",
    ):
        assert part in expected, part
    panel.locator("[data-share]").click()
    link = page.evaluate("navigator.clipboard.readText()")
    assert link.startswith(root + "tools/session/?")
    page.goto(link)
    expect(code).to_have_text(expected)
    with page.expect_download() as job:
        panel.locator("[data-save]").click()
    assert job.value.suggested_filename == "session.py" and job.value.path().read_text() == expected
    field("http1").uncheck()
    field("http2").uncheck()
    field("version").select_option("2")
    expect(field("ech")).to_be_disabled()
    expect(panel.locator(".config-error")).to_contain_text("HTTP/3 requires TLS 1.3")
    expect(panel.locator("[data-save]")).to_be_disabled()
    panel.locator("[data-reset]").click()
    assert code.text_content() == default
    expect(panel.locator("details[open]")).to_have_count(1)
    print("Checked the combined session builder, validation and shared downloads", flush=True)


def check_parameters(page, root):
    visit(page, root, "api/sessions/")
    group = page.locator(".api-parameters").first
    expect(group.locator('[id="niquests.Session--verify"] .param-type a')).to_have_text("TLSVerifyType")
    search = group.locator('input[type="search"]')
    search.fill("multiplex")
    expect(group.locator(".api-param:visible")).to_have_count(1)
    row = group.locator('[id="niquests.Session--multiplexed"]')
    expect(row.locator(".param-default")).to_have_text("False")
    expect(group.locator("summary a")).to_have_count(0)
    row.locator("summary").focus()
    page.keyboard.press("Enter")
    expect(row.locator("p").first).to_be_visible()
    expect(row.locator("p")).to_contain_text("gather()")
    page.goto(root + "api/sessions/#niquests.Session--resolver")
    expect(search).to_have_value("")
    resolver = group.locator('[id="niquests.Session--resolver"]')
    expect(resolver.locator("p").first).to_be_visible()
    resolver.locator(".param-type a").click()
    page.wait_for_url(root + "api/typing/#niquests.typing.ResolverType")
    print("Checked API parameter filters, defaults, deep links and type destinations", flush=True)


def check_scheduler(page, root):
    visit(page, root, "tools/architecture/#scheduler")
    panel = page.locator("#scheduling")
    panel.locator("[name=slow]").check()
    counts = panel.locator(".schedule-counts strong")
    expect(counts).to_have_text(["76", "24", "0"])
    panel.locator("[data-step]").click()
    expect(counts).to_have_text(["76", "18", "6"])
    expect(panel.locator(".streams .free")).to_have_count(6)
    panel.locator("[data-step]").click()
    expect(counts).to_have_text(["70", "24", "6"])
    panel.locator("[data-play]").click()
    expect(panel.locator("[data-play]")).to_have_text("Pause")
    panel.locator("[data-play]").click()
    for limit, connections in itertools.product((1, 8), (1, 3, 4)):
        panel.locator("[name=limit]").select_option(str(limit))
        panel.locator("[name=connections]").select_option(str(connections))
        totals = panel.evaluate("""panel => {
            const step=panel.querySelector("[data-step]");
            const seen=new Map();
            for (let i=0; i<205; i++) {
                const [queued,active,done]=[...panel.querySelectorAll(".schedule-counts strong")].map(x=>+x.textContent);
                const live=new Set();
                for (const cell of panel.querySelectorAll(".streams span:not(.free)")) {
                    const id=cell.textContent;
                    if (seen.has(id) && seen.get(id)!==cell) throw Error("request moved");
                    seen.set(id,cell);
                    live.add(id);
                }
                if (active!==live.size || queued+active+done!==100) throw Error("lost request");
                if (step.disabled) {
                    if (done!==100 || seen.size!==100) throw Error("missing completion");
                    return [...panel.querySelectorAll(".lanes>div>span")].map(x=>+x.textContent.match(/(\\d+) done/)[1]);
                }
                step.click();
            }
            throw Error("simulation stalled");
        }""")
        assert sum(totals) == 100
        if connections > 1:
            assert totals[0] < min(totals[1:])
    print("Checked scheduler saturation, redistribution and completion for both stream limits", flush=True)


def check_tools(page, root):
    for old, new in [
        ("user/quickstart.html#dns-resolution", "guide/dns/#dns-resolution"),
        ("api.html#niquests.Response.oheaders", "api/models/#niquests.Response.oheaders"),
        ("index.html#the-api-documentation-guide", "api/#api-reference"),
        ("user/advanced.html?from=old#niquests.hooks.LifeCycleHook", "api/hooks/?from=old#niquests.hooks.LifeCycleHook"),
    ]:
        page.goto(root + old, wait_until="commit")
        page.wait_for_url(root + new)
        assert page.evaluate('!!document.querySelector(":target")')
    page.goto(root + "search.html?q=streaming", wait_until="commit")
    field = page.locator('input[name="search"]')
    expect(field).to_have_value("streaming")
    result = page.locator('[aria-label="Search results"] li a').first
    for query, route in [
        ("streaming", "guide/streaming"),
        ("SSE", "guide/sse"),
        ("migrate from HTTPX", "dev/migrate"),
        ("AsyncSession", "api/sessions"),
    ]:
        field.fill(query)
        expect(result).to_have_attribute("href", re.compile(re.escape(root + route + "/")))
    visit(page, root, "tools/curl/")
    source = page.locator(".generated code")
    command = page.locator("#workbench textarea")
    cases = [
        "curl 'https://example.org/?q=sample' -H 'Authorization: sample'",
        'curl https://example.org/ --json \'{"secret":"sample","test":true}\'',
        "curl https://example.org -b 'session=sample' -u user:sample",
        "curl -d 'a=1&b=2' https://example.org/",
        "curl https://example.org -F 'file=@name.txt' -F 'a=1'",
    ]
    for example in cases:
        command.fill(example)
        for async_, session, stream in itertools.product([False, True], repeat=3):
            page.locator("#workbench .choices button").nth(int(async_)).click()
            page.locator('[name="session"]').set_checked(session)
            page.locator('[name="stream"]').set_checked(stream)
            code = source.text_content()
            assert "sample" not in code and "niquests" in code, code
            compile(code, "curl", "exec")
    # Execute generated form uploads against a loopback echo server.
    with tempfile.TemporaryDirectory() as work:
        (Path(work) / "name.txt").write_text("hello")
        for async_ in (False, True):
            page.locator("#workbench .choices button").nth(int(async_)).click()
            page.locator('[name="session"]').set_checked(async_)
            page.locator('[name="stream"]').uncheck()
            for args, content in [("-d 'a=1&b=2'", "a=1&b=2"), ("-F 'file=@name.txt' -F 'a=1'", "hello")]:
                command.fill(f"curl {root}echo {args}")
                run = subprocess.run(
                    [sys.executable, "-c", source.text_content()],
                    cwd=work,
                    timeout=15,
                    check=True,
                    stdout=subprocess.PIPE,
                    text=True,
                )
                assert run.stdout.startswith("200\n") and content in run.stdout, run.stdout
            page.locator('[name="stream"]').check()
            command.fill(f"curl {root}assets/share.png")
            output = subprocess.check_output([sys.executable, "-c", source.text_content()], cwd=work, timeout=15)
            assert sum(map(int, output.splitlines())) == (SITE / "assets/share.png").stat().st_size
    for invalid in ["--unknown", "| other", "-F 'a=1' -d 'b=2'", '-H "X-Test: $VALUE"']:
        command.fill("curl https://example.org " + invalid)
        assert not source.text_content().strip()
    visit(page, root, "tools/session/?section=tls")
    default = source.text_content()
    assert "with niquests.Session() as session:" in default
    assert "verify=" not in default and "disable_http3" not in default
    expect(page.locator("[data-reset]")).to_be_disabled()
    trust_field = page.locator('[name="trust"]')
    strategy_field = page.locator('[name="strategy"]')
    warning = page.locator(".tls-warning")
    expect(warning).to_be_hidden()
    expect(page.locator("#ech-hint")).to_have_text("Choose Rustls or BoringSSL TLS backend.")
    for field in (trust_field, strategy_field):
        expect(field.locator('option[value="none"]')).to_contain_text("⚠")
    trust_field.select_option("none")
    expect(strategy_field).to_be_disabled()
    expect(page.locator('[name="strict"]')).to_be_disabled()
    expect(warning).to_be_visible()
    expect(warning).to_contain_text("local testing")
    page.locator("button[value=async]").click()
    expect(source).to_contain_text("niquests.AsyncSession(verify=False)")
    assert "revocation_configuration" not in source.text_content()
    page.locator("[data-share]").click()
    page.goto(page.evaluate("navigator.clipboard.readText()"))
    expect(warning).to_be_visible()
    expect(source).to_contain_text("niquests.AsyncSession(verify=False)")
    page.locator("[data-reset]").click()
    expect(warning).to_be_hidden()
    expect(strategy_field).to_be_enabled()
    assert source.text_content() == default
    configs = page.evaluate("""() => {
        const get=k=>document.querySelector('[name="'+k+'"]');
        const sources=[];
        for (const backend of get("backend").options)
        for (const version of get("version").options)
        for (const policy of get("strategy").options)
        for (const trust of get("trust").options) {
          if (trust.value==="none" && policy.value) continue;
          get("version").value=version.value;
          get("strategy").value=policy.value;
          get("trust").value=trust.value;
          get("backend").value=backend.value;
          get("backend").dispatchEvent(new Event("input",{bubbles:true}));
          for (const strict of [false,true]) {
            if (strict && get("strict").disabled) continue;
            get("strict").checked=strict;
            for (const ech of [false,true]) {
              if (ech && get("ech").disabled) continue;
              get("ech").checked=ech;
              get("ech").dispatchEvent(new Event("input",{bubbles:true}));
              const code=document.querySelector(".generated code").textContent;
              sources.push([backend.value,version.value,trust.value,policy.value,strict,ech,code]);
            }
          }
        }
        return sources;
    }""")
    assert len(configs) == len({row[-1] for row in configs}) == 304
    for backend, version, trust, strategy, strict, ech, code in configs:
        assert "disable_http3" not in code and "verify=True" not in code
        assert ('verify="/path/to/ca.pem"' in code) == (trust == "custom")
        assert ("verify=False" in code) == (trust == "none")
        assert ("revocation_configuration=None" in code) == (strategy == "none")
        assert ("strict_mode=True" in code) == strict
        assert ("resolver=" in code) == ("tls_ech_accepted" in code) == ech
        assert ("allow_redirects=False" in code) == ("https://encryptedsni.com" in code) == ech
        if ech:
            assert backend in {"rtls", "utls"} and version != "2"
        compile(code, "TLS configuration", "exec")
        # Instantiate every configuration without sending an HTTP request.
        prefix, separator, _ = code.partition("    r = session.get(")
        assert separator
        namespace = {}
        exec(compile(prefix + "    pass\n", "TLS session", "exec"), namespace)
        session = namespace["session"]
        assert session.verify == {"default": True, "custom": "/path/to/ca.pem", "none": False}[trust]
        tls = session._tls_configuration
        assert getattr(tls, "backend", None) == (None if backend == "auto" else backend)
        if version:
            assert tls.min_version == tls.max_version and tls.min_version.name == f"TLSv1_{version}"
        policy = session._revocation_configuration
        if strategy == "none":
            assert policy is None
        else:
            assert policy.strict_mode == strict
            if strategy:
                assert policy.strategy.name == strategy

    page.locator("[data-reset]").click()
    assert source.text_content() == default
    strict = page.locator('[name="strict"]')
    ech = page.locator('[name="ech"]')
    for backend in ("rtls", "utls"):
        page.locator('[name="backend"]').select_option(backend)
        ech.check()
        assert 'resolver="doh+cloudflare://"' in source.text_content()
        page.locator('[name="version"]').select_option("2")
        expect(ech).to_be_disabled()
        expect(ech).not_to_be_checked()
        page.locator('[name="version"]').select_option("3")
    ech.check()
    strict.check()
    page.locator('[name="strategy"]').select_option("none")
    expect(strict).to_be_disabled()
    expect(strict).not_to_be_checked()
    expect(warning).to_contain_text("may accept revoked certificates")
    assert "verify=" not in source.text_content()
    page.locator("[data-share]").click()
    url = page.evaluate("navigator.clipboard.readText()")
    assert url.startswith(root + "tools/session/?")
    expected = source.text_content()
    page.goto(url)
    assert source.text_content() == expected
    expect(strict).to_be_disabled()
    expect(ech).to_be_checked()
    with page.expect_download() as job:
        page.locator(".generated [data-save]").click()
    assert job.value.suggested_filename == "session.py"
    assert job.value.path().read_text() == expected
    check_protocols(page, root)
    visit(page, root, "tools/exceptions/")
    page.locator("#workbench textarea").fill("TimeoutError\nniquests.exceptions.ConnectTimeout: timed out")
    expect(page.locator(".error-entry:visible h2")).to_have_attribute("id", "ConnectTimeout")
    visit(page, root, "tools/compatibility/")
    for cell in page.locator(".runtime-table button").all():
        cell.click()
        assert page.locator(".step-info p").inner_text().strip()
    visit(page, root, "tools/architecture/")
    page.locator(".choices button").last.click()
    expect(page.locator(".step-info")).to_contain_text("WASI adapter")
    print("Checked tools, generated code and shared configurations", flush=True)


def check_search_and_replay(page, root):
    page.set_viewport_size({"width": 1440, "height": 920})
    visit(page, root, "")
    first_release = page.get_by_role("link", name="21 Sep 2023 first 3.x release")
    expect(first_release).to_have_attribute("href", "https://pypi.org/project/niquests/3.0.0b0/")
    resolution = page.get_by_role("link", name="2.4 days median issue resolution")
    expect(resolution).to_have_attribute(
        "href",
        "https://github.com/search?type=issues&q=repo:jawah/niquests+repo:jawah/urllib3.future+"
        "repo:jawah/qh3+repo:jawah/wassima+is:issue+is:closed+reason:completed+closed:%3C%3D2026-12-22",
    )
    expect(page.locator(".repo-stars")).to_be_visible()
    visit(page, root, "guide/http3/")
    page.locator(".code-stack:has(.record-http3) .tabbed-labels label").first.click()
    page.locator('[aria-controls="replay-http3"]').click()
    expect(page.locator("#replay-http3 .tape-output")).to_contain_text("HTTP/3.0", timeout=30000)
    visit(page, root, "api/?q=iter_content")
    expect(page.locator(".symbol-results a")).to_have_count(2)
    visit(page, root, "tools/session/?section=tls")
    page.locator('[name="backend"]').select_option("utls")
    page.locator('[name="ech"]').check()
    expect(page.locator(".generated code")).to_contain_text("tls_ech_accepted")
    for width in [1440, 390]:
        page.set_viewport_size({"width": width, "height": 844})
        visit(page, root, "guide/streaming/")
        page.locator('.md-search__button:visible, [data-md-component="search-toggle"]:visible').click()
        page.locator('input[name="search"]').fill("Streaming")
        expect(page.locator('[aria-label="Search results"] li').first).to_be_visible(timeout=10000)
        page.keyboard.press("Escape")
        expect(page.locator('input[name="search"]')).to_be_hidden()
        check_wheel(page)
    page.set_viewport_size({"width": 1440, "height": 920})
    print("Checked replay, tools, search and scrolling after dismissal", flush=True)


def run_browser_examples(page, root):
    visit(page, root, "playground/")
    for task, marker in [("fetch", "world"), ("send", "Niquests")]:
        page.locator(f".lab-tabs [value={task}]").click()
        for mode in ["sync", "async"]:
            page.locator(f".lab-modes [value={mode}]").click()
            page.locator(".lab .run").click()
            page.locator(".lab:not([aria-busy])").wait_for(timeout=90000)
            expect(page.locator(".lab [role=status]")).to_have_text("Finished")
            expect(page.locator(".lab .output")).to_contain_text(marker)
    count = 0
    for file in manual.canonical_pages(SITE):
        doc = BeautifulSoup(file.read_text(), "html.parser")
        for i, element in enumerate(doc.select("article .play pre code")):
            page.locator(".lab textarea").fill(element.get_text())
            page.locator(".lab .run").click()
            page.locator(".lab:not([aria-busy])").wait_for(timeout=90000)
            output = page.locator(".lab .output").text_content()
            assert page.locator(".lab [role=status]").inner_text() == "Finished", (file, i, output[-600:])
            assert output.strip(), (file, i, "Missing example output")
            if file.parent.name == "sse":
                expected = 2 if "range(2)" in element.get_text() else 3
                marker = "event: ping" if "raw=True" in element.get_text() else "ping "
                assert output.count(marker) == expected, (file, i, output)
            if file.parent.name == "websockets":
                assert output.strip() == "Hello from Niquests", (file, i, output)
            count += 1
    assert count > 0
    page.get_by_role("button", name="Asyncio requests", exact=True).click()
    page.locator(".lab .run").click()
    page.locator(".lab:not([aria-busy])").wait_for(timeout=30000)
    expect(page.locator(".inspect-meta option")).to_have_count(2)
    page.locator(".inspect-tabs button").filter(has_text="Body").click()
    expect(page.locator(".inspect-preview summary").first).to_be_visible()
    visit(page, root, "")
    page.get_by_role("tab", name="WebSockets").click()
    live = page.locator(".sample[data-live=websockets]")
    expect(live.locator(".watch")).to_have_count(0)
    editor = live.locator("textarea")
    echo = page.locator(".echo")
    field = echo.get_by_label("Your message")
    original = editor.input_value()
    editor.fill("# edited\n" + original)
    expect(field).to_be_disabled()
    live.locator("[data-tool=reset]").click()
    expect(field).to_be_enabled()
    editor.fill(editor.input_value().replace("Hello from Niquests", "Hello from the homepage"))
    expect(field).to_have_value("Hello from the homepage")
    live.locator(".run").click()
    expect(live.locator("[role=status]")).to_have_text("Finished", timeout=90000)
    expect(live.locator(".output")).to_have_text("Hello from the homepage")
    expect(echo.locator("output")).to_have_text("Hello from the homepage")
    message = 'Hello "Niquests" 👋 $&'
    field.fill(message)
    assert json.dumps(message, ensure_ascii=False) in editor.input_value()
    echo.get_by_role("button", name="Send").click()
    expect(echo.locator("output")).to_have_text(message, timeout=30000)
    print(f"Ran {count} examples, five playground presets and the live homepage WebSocket echo", flush=True)


def check_cookbook(page, root):
    visit(page, root, "cookbook/")
    catalog = page.locator("#recipes")
    cards = catalog.locator("li:visible")
    expect(cards).to_have_count(28)
    field = catalog.get_by_role("searchbox")
    field.fill("FastAPI")
    expect(cards).to_have_count(3)
    field.fill("pagination")
    expect(cards).to_have_count(1)
    catalog.get_by_label("Difficulty").select_option("Advanced")
    expect(catalog.get_by_role("status")).to_contain_text("No matches")
    catalog.get_by_role("button", name="Reset").click()
    catalog.get_by_label("Example format").select_option("Replay")
    expect(cards).to_have_count(21)
    catalog.get_by_label("Difficulty").select_option("Advanced")
    expect(cards).to_have_count(3)
    cards.get_by_text("Compare three TLS backends").click()
    page.wait_for_url(root + "cookbook/tls-backends/")
    expect(page.locator('.main-links [aria-current="location"]')).to_have_text("Examples")
    print("Checked cookbook search, filters and navigation", flush=True)


def check_recipe(page, root, path, archive, name, live):
    stem = Path(name).stem
    slug = stem.removesuffix("_async")
    visit(page, root, f"cookbook/{slug}/")
    stack = page.locator(".code-stack")
    if stack.locator(".tabbed-labels").count():
        stack.locator(".tabbed-labels label").nth(int(stem.endswith("_async"))).click()
    source = stack.locator(".language-python:visible code").text_content().rstrip()
    stack.locator("[data-tool=copy]:visible").click()
    page.wait_for_function("async text => await navigator.clipboard.readText() === text", arg=source)
    with page.expect_download() as job:
        stack.locator("[data-tool=save]:visible").click()
    assert job.value.suggested_filename == name, name
    assert job.value.path().read_bytes() == archive.read(name) == (source + "\n").encode(), name

    # Every example starts with an empty directory and no command-line arguments.
    if not live and slug not in {
        "bounded-concurrency",
        "chat",
        "fastapi-test",
        "login",
        "pytest-client",
        "retries",
        "tls-backends",
    }:
        return False

    (path / name).write_text(source)
    output = subprocess.check_output([sys.executable, name], cwd=path, timeout=60, text=True).strip()
    lines = output.splitlines()
    assert output, name
    if slug == "api-client":
        assert re.fullmatch(r"jawah/niquests \d+ stars\njawah/urllib3\.future \d+ stars", output), output
    elif slug == "pagination":
        assert int(output.split()[0]) > 0 and "releases\nFirst five:" in output
    elif slug == "cache":
        assert lines[0].startswith("Release ") and lines[1] == lines[0].replace("Release ", "Cached ")
    elif slug == "multiplex":
        assert len(lines) == 20 and lines[0].startswith("niquests ") and lines[-1].startswith("requests ")
    elif slug == "availability":
        assert [line.split()[0] for line in lines] == ["200", "200", "503"], output
    elif slug == "as-completed":
        assert sorted(lines) == ["/delay/1 200", "/get 200"]
    elif slug == "compare":
        assert [line.split()[0] for line in lines] == ["Sequential", "Threads", "Asyncio", "Multiplexed"]
    elif slug == "download":
        wheel = next(path.glob("niquests-*.whl"))
        assert output == "Saved " + wheel.name
        with zipfile.ZipFile(wheel) as package:
            assert "niquests/__init__.py" in package.namelist() and package.testzip() is None
    elif slug == "parallel-downloads":
        for package in ("niquests", "qh3", "wassima"):
            assert json.loads((path / f"{package}.json").read_bytes())["info"]["name"].lower() == package
    elif slug == "resume":
        assert lines[0] == "Paused at 1024" and lines[1].startswith("Complete ") and int(lines[1].split()[1]) > 1024
    elif slug == "fastapi-dependency":
        assert re.fullmatch(r"niquests \S+\ncharset-normalizer \S+", output), output
    elif slug == "fastapi-test":
        assert output == ("201 422" if stem.endswith("_async") else "Flask 201 422\nFastAPI 201 422")
    elif slug == "pytest-client":
        assert "2 passed" in output
    elif slug == "http3-check":
        assert lines[0].startswith("Request 1 HTTP/") and lines[1].startswith("Alt-Svc ")
        assert "Connected over HTTP/3" in output or "Request 2 HTTP/" in output
    elif slug == "diagnose":
        assert "Request 1" in output and "Request 2" in output
    elif slug == "tls-backends":
        assert [line.split()[0] for line in lines] == ["ssl", "rtls", "utls"], output
        assert all(re.fullmatch(r"\w+ HTTP/1\.1 TLSv1_[23] 200", line) for line in lines), output
    elif slug == "certificate":
        assert "Subject " in output and "Expires " in output
    elif slug == "request-log":
        assert lines[::2] == ["Sending GET httpbingo.org"] * 2
        assert [line.split()[1] for line in lines[1::2]] == ["200", "404"]
    elif slug == "browser-client":
        assert lines[0].startswith("niquests ") and lines[1].startswith("Requires Python ")
    else:
        expected = {
            "bounded-concurrency": "500 orders shipped",
            "chat": "Hello world!",
            "dns-routing": "200 https://httpbingo.org/get\n200 https://www.cloudflare.com/robots.txt",
            "form": "niquests\nitem,total\norders,42\nreturns,2",
            "json-lines": "100 records, last ID 99",
            "login": "Guest\nAda",
            "retries": "tea 12\ncoffee 8\nmilk 5\n4 attempts",
            "upload": "HTTP 200 for 1000 orders",
            "websocket": "Order 42 queued\nOrder 42 shipped",
        }
        assert output == expected[slug], (name, output)
    return True


def scripts(page, root, live):
    with tempfile.TemporaryDirectory() as work:
        visit(page, root, "cookbook/")
        path = Path(work)
        with page.expect_download() as job:
            page.locator('article a[href$="niquests-cookbook.zip"]').click()
        with zipfile.ZipFile(job.value.path()) as archive:
            names = [name for name in archive.namelist() if name.endswith(".py")]
            count = 0
            for name in names:
                with tempfile.TemporaryDirectory(dir=path) as workdir:
                    work = Path(workdir)
                    count += check_recipe(page, root, work, archive, name, live)
            assert count == (len(names) if live else 11), count
        print(f"Matched {len(names)} copied examples to their downloads and ZIP entries and ran {count} scripts", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="Include Pyodide CDN, PyPI, HTTPBingo and WebSocket requests")
    live = parser.parse_args().live
    with recipes.serve(SITE) as root, sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.getenv("DOCS_BROWSER_CHANNEL"))
        page = browser.new_page(permissions=["clipboard-read", "clipboard-write"])
        if not live:
            page.route("https://api.github.com/repos/jawah/niquests", lambda route: route.abort("internetdisconnected"))
        page.set_default_timeout(10000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        try:
            check_scrolling(page, root)
            check_pages(page, root)
            check_agent_copy(page, root)
            check_navigation(page, root)
            check_migration(page, root)
            check_extensions(page, root)
            check_cookbook(page, root)
            check_diagrams(page, root)
            check_skill(page, root)
            check_contributing(page, root)
            check_feature_cloud(page, root)
            check_throughput(page, root)
            check_examples(page, root)
            check_session_builder(page, root)
            check_parameters(page, root)
            check_scheduler(page, root)
            check_tools(page, root)
            check_search_and_replay(page, root)
            scripts(page, root, live)
            if live:
                run_browser_examples(page, root)
            assert not errors, errors[:5]
        finally:
            browser.close()


if __name__ == "__main__":
    main()
