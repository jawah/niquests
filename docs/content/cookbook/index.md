---
hide: [toc]
---

# Examples

<div class="recipe-intro" markdown="1">

Pick a task, then run it in your browser or replay a recorded session. Copy any Python example into a file and run it without command-line arguments. Install Niquests and any packages listed on the page first.

[Download all 28 examples](../niquests-cookbook.zip){ .md-button .md-button--primary download="niquests-examples.zip" }

</div>

<div id="recipes" markdown="1">

<section markdown="1">

<span id="everyday-requests" class="old-fragment"></span>

## Working with APIs

- [**Build a GitHub API client** Compare repository stars with a shared base URL and headers. *Beginner · 2 min* `Run live`](api-client.md){ data-icon="lock-keyhole" }
- [**List GitHub releases** Follow pagination links to collect release tags across pages. *Beginner · 2 min* `Run live`](pagination.md){ data-icon="layers" }
- [**Send a form with a file** Attach a CSV report to a multipart form and inspect the receipt. *Beginner · 2 min* `Run live`](form.md){ data-icon="file-up" }
- [**Handle rate limits** Retry a request after HTTP 429 and respect Retry-After. *Intermediate · 3 min* `Replay`](retries.md){ data-icon="clock" }
- [**Stay signed in** Keep a login cookie between requests to a local FastAPI app. *Beginner · 2 min* `Replay`](login.md){ data-icon="lock-keyhole" }
- [**Cache responses on disk** Read a package version from SQLite in a new session. *Beginner · 2 min* `Replay`](cache.md){ data-icon="database" }

</section>

<section markdown="1">

<span id="performance" class="old-fragment"></span>

## Concurrency models

- [**Check 20 package versions** Fetch PyPI releases concurrently without asyncio or threads. *Intermediate · 2 min* `Replay`](multiplex.md){ data-icon="layers" }
- [**Check website availability** Report several HTTP statuses with asyncio.gather, including failures. *Beginner · 2 min* `Run live`](availability.md){ data-icon="activity" }
- [**Process 1,000 URLs** Let 12 asyncio workers share the work of checking 1,000 orders. *Intermediate · 4 min* `Replay`](bounded-concurrency.md){ data-icon="workflow" }
- [**Process responses as they arrive** Read a fast result while a slower request is still in flight. *Intermediate · 3 min* `Replay`](as-completed.md){ data-icon="clock" }
- [**Compare concurrency models** Time sequential requests, threads, asyncio and multiplexing side by side. *Intermediate · 3 min* `Replay`](compare.md){ data-icon="activity" }

</section>

<section markdown="1">

## Files and streaming

- [**Download a Python wheel** Stream the latest Niquests wheel from PyPI with a progress bar. *Beginner · 3 min* `Replay`](download.md){ data-icon="download" }
- [**Upload a CSV report** Generate 1,000 rows and track the upload with a hook. *Beginner · 3 min* `Replay`](upload.md){ data-icon="file-up" }
- [**Download files in parallel** Save three PyPI metadata files concurrently with asyncio. *Intermediate · 3 min* `Replay`](parallel-downloads.md){ data-icon="file-down" }
- [**Resume a download** Pause after 1,024 bytes and fetch the rest with a Range request. *Advanced · 4 min* `Replay`](resume.md){ data-icon="refresh-cw" }
- [**Read a JSON Lines feed** Count records as they arrive without buffering a full dataset. *Beginner · 2 min* `Run live`](json-lines.md){ data-icon="layers" }

</section>

<section markdown="1">

## Integrations

- [**Use Niquests as a FastAPI dependency** Share one AsyncSession across requests with Depends and lifespan. *Intermediate · 3 min* `Replay`](fastapi-dependency.md){ data-icon="workflow" }
- [**Test FastAPI and Flask** Run the same order checks against ASGI and WSGI apps in memory. *Beginner · 3 min* `Replay`](fastapi-test.md){ data-icon="flask-conical" }
- [**Stream an LLM reply** Read chat completion chunks over SSE without a model or API key. *Intermediate · 3 min* `Replay`](chat.md){ data-icon="radio" }
- [**Receive WebSocket notifications** Follow two order updates over a single WebSocket connection. *Beginner · 2 min* `Run live`](websocket.md){ data-icon="cable" }
- [**Test an API client with pytest** Check a product lookup and a missing item using a pytest fixture. *Intermediate · 3 min* `Replay`](pytest-client.md){ data-icon="flask-conical" }

</section>

<section markdown="1">

<span id="advanced" class="old-fragment"></span>

## Inside Niquests

- [**Check HTTP/3 support** See which protocol a website advertises and which one you use. *Beginner · 2 min* `Replay`](http3-check.md){ data-icon="globe" }
- [**Diagnose a slow request** Compare DNS, TCP and TLS timings on two calls to one host. *Intermediate · 3 min* `Replay`](diagnose.md){ data-icon="activity" }
- [**Choose DNS per service** Keep one host on system DNS and use DNS over HTTPS for the rest. *Advanced · 3 min* `Replay`](dns-routing.md){ data-icon="globe" }
- [**Compare three TLS backends** Try the same HTTPS call with OpenSSL, Rustls and BoringSSL. *Advanced · 3 min* `Replay`](tls-backends.md){ data-icon="shield-check" }
- [**Check certificate expiry** Read the subject and expiration date of a site’s TLS certificate. *Intermediate · 2 min* `Replay`](certificate.md){ data-icon="shield-check" }
- [**Log outgoing requests** Record the method, host, status and response time with session hooks. *Intermediate · 2 min* `Replay`](request-log.md){ data-icon="activity" }
- [**Run Python in the browser** Look up Python requirements with the same code in Pyodide and CPython. *Beginner · 2 min* `Run live`](browser-client.md){ data-icon="globe" }

</section>

</div>
