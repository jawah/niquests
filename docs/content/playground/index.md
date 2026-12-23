---
hide: [toc]
template: playground.html
---

# Python playground

Run Python in your browser. Use public test data for HTTPBingo. Expand the editor for fullscreen and press Esc to return.

<div data-playground="full"></div>

## Try this next

- **Inspect the response**. Run **Fetch data** and expand `args` under **Body**. Compare **Headers** with the headers Niquests prepared under **Request**.
- **Change the request**. Replace `"world"` with your name and press Ctrl+Enter or ⌘+Enter. Look for your change in the response.
- **Send two requests**. Run **Asyncio requests**, then pick either response from the menu. Try `responses[0].url` at the `>>>` prompt.

??? info "How the playground works"

    The first run loads Pyodide from jsDelivr, the Niquests wheel from this site and its dependencies from PyPI. Only run code you trust. Browser rules apply to cross-origin requests, cookies and networking. For direct control over DNS, TLS or HTTP versions, [run Python locally](../user/install.md).

    Save a response in a variable or a list to inspect it. Each run previews up to 12 new responses and the first 32 KiB of each buffered body as UTF-8. Browser rules can hide cookies and headers. Elapsed time measures the wait for a response, excluding subsequent reads of a stream.

    Choose **Sync** or **Async** for a single request. **Asyncio requests** uses `asyncio.gather()` to run two requests together. You can paste any preset into a Python script. The editor also accepts top-level `await` for quick experiments. Synchronous calls require browser support for JavaScript Promise Integration (JSPI).

    The editor keeps your edits separately for each example. **Reset** restores the example code and keeps your variables. **Stop** interrupts execution and discards the worker. Reload to clear everything.

[Read the Quickstart](../user/quickstart.md) · [Explore Pyodide support](../guide/pyodide.md)
