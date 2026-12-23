# Writing documentation { #documentation-contributions }

Edit Markdown in `docs/content/`. The navigation is in `zensical.toml`, and the theme overrides are in `docs/overrides/`. The build generates the API references from the checkout and the release notes from `HISTORY.md`.

## Preview a change

[Set up a checkout](../contributing.md#new-contributors) with Python 3.12 and Nox. From the project root, run the following commands.

```sh
nox -s docs
python -m http.server 8765 --bind 127.0.0.1 --directory docs/_build/zensical
```

Open `http://127.0.0.1:8765/`. After editing a page, run `nox -r -s docs` again and refresh the browser.

## Add a page

When adding a page, give its route a unique title and a one-sentence description in `docs/pages.json`. Link to it from a related guide. For a moved heading, preserve its anchor in the new guide and add the mapping to `docs/fragments.json`. The build checks the sitemap, search index, links and heading anchors.

Each route in `docs/redirects.json` keeps an old `.html` URL working. Keep the route even if its anchor map is empty. The build uses the same destinations for the named references in `docs/labels.json` so other projects can keep linking through `objects.inv`.

Write a short **Copy for agent** note for the route in `docs/agent.json`. Name the Niquests calls and the constraint a developer is most likely to miss. The menu adds the version and canonical link. **Copy page** keeps the full Markdown.

The [documentation workflow](https://github.com/jawah/niquests/blob/main/.github/workflows/docs.yml) installs Chromium and the optional packages for `python docs/browser.py`. Pull requests use local examples and a loopback server. A push to `main` or a manual run adds `--live` to exercise Pyodide and public test services.

## Make examples useful

Use `sh` fences for shell commands. Omit the `$` prompt so readers can copy the commands directly. The build adds pip, uv, PDM and Poetry tabs for standalone `pip install` examples. Quote extras and version constraints, as in `pip install "niquests[utls]"`. Use `console` for transcripts that include output.

Test each complete Python example as a standalone file. For async scripts, include `import asyncio`, define the coroutine and start it with `asyncio.run(main())`. Top-level `await` works in the Playground but fails in a Python file.

Mark Python examples with one of these fenced block attributes. The documentation checks expect each example to have exactly one purpose.

| Example | Fence attributes | Reader action |
| --- | --- | --- |
| Complete, browser-compatible code | `{.python .play}` | Edit and run in Pyodide |
| Recorded native exchange | `{.python .record-http3}` | Replay and download |
| Script requiring a private service or credentials | `{.python .download .local-setup}` | Configure and run locally |
| Fragment that depends on earlier code | `{.python .snippet}` | Copy |

Start the fence with three backticks followed by the attributes. Give live examples their own imports and a visible result. Run them in the browser with public test data. Use a replay for complete scripts that need native networking, optional packages or sample files. Reserve local setup for scripts that need the reader’s own credentials or infrastructure. Explain what to replace before the code.

In Examples, make every Python block a complete script. Include sample inputs and avoid required command-line arguments. The browser checks compare the visible code, clipboard, downloaded file and ZIP entry. Add an output check in `docs/browser.py` and mark examples that can run without the network there.

## Record a native example

Use a fence such as ```` ```{.python .record-http3} ```` in a guide for a complete script that needs the native transport. Each name must be unique. The home page reuses the recorded guide source. Keep every line of standard output suitable for publication.

Review the marked examples before running the recorder in a clean Python 3.12 environment on Linux or macOS. It runs each script in a temporary directory, contacts public demo endpoints and starts a local service for the Unix socket examples. The docs build checks each recording against its source without running the recorder.

```sh
python -m pip install -r docs/requirements-record.txt ".[rtls,utls,ws,ocsp]"
python docs/record.py
nox -s docs
```

Review `docs/recordings.json` together with the code. Each line is timestamped from the start of the Python process. Refresh the recordings when the examples, Niquests version or relevant dependency requirements change.

## Check the rendered site

In a separate Python 3.12 environment, install the browser dependencies and run the same checks as a documentation pull request. Build the site first.

```sh
python -m pip install -r docs/requirements.txt ".[rtls,utls,ws,ocsp]" fastapi flask pytest tqdm trustme "niquests-cache>=0.2.4,<1" "playwright>=1.56,<2"
python -m playwright install chromium
python docs/check_skill.py
python docs/browser.py
```

Check your page on a phone-sized screen and a wide one, with both palettes. Try keyboard navigation, copying commands and downloading examples. For a live Pyodide example, run `python docs/browser.py --live` with internet access.

## Check the Niquests skill

Edit `skills/niquests/SKILL.md` and the relevant files in `references/`. Rebuild before testing. The build checks both archives against the source. After reviewing the examples, run `python docs/check_skill.py` to exercise the Python functions in the ZIP with local HTTP/1.1 and HTTP/2 servers and in-process applications. Add a behavior check for each new helper. Keep real credentials and external services out of these checks.
