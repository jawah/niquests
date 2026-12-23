(() => {
  const toolbar = document.querySelector(".migration-tools");
  const picker = toolbar.querySelector(".client-picker");
  const tabs = [...picker.querySelectorAll("a")];
  const panels = [...document.querySelectorAll(".migration-path")];
  const toc = [...document.querySelectorAll("[data-md-component=toc] a[href^='#']")];
  toolbar.append(document.getElementById("migration-agent").content);
  const prompt = toolbar.querySelector("#migration-prompt");
  const preview = toolbar.querySelector("[data-migrate-preview]");
  const copy = toolbar.querySelector("[data-migrate-copy]");
  const pageCopy = document.querySelector("#page-actions [data-agent]");
  const guide = document.querySelector("link[rel=canonical]").href;
  for (const pair of document.querySelectorAll(".migration-path .tabbed-set")) {
    const labels = pair.querySelectorAll(".tabbed-labels label");
    pair.querySelectorAll(".snippet-actions strong").forEach((heading,index) => {
      heading.title = heading.textContent.trim();
      heading.lastChild.textContent = labels[index].textContent.trim();
    });
  }
  const instructions = {
    httpx: [
      "Replace Client with Session and AsyncClient with AsyncSession. Check for Trio usage before changing the async runtime.",
      "Preserve follow_redirects, including its default of false, using allow_redirects per request. Preserve strict 2xx checks and translate HTTPStatusError at the caller boundary.",
      "Map content= to data= for raw bodies. Check URL joins, repeated query keys, proxy mounts, streaming and the separate write and pool timeouts."
    ],
    aiohttp: [
      "Reuse AsyncSession with the same lifetime as ClientSession. Preserve trust_env (false by default in aiohttp), base URLs, cookies and raise_for_status policy.",
      "For buffered responses use await session.get(), then status_code, content, text and json() without awaiting the body. Preserve content-type checks where callers rely on them.",
      "For streaming use async with await session.get(url, stream=True) and async for chunk in await response.iter_content(size). Preserve cancellation and close on early exit.",
      "Keep total deadlines and global concurrency limits separate from connect/read timeouts and per-origin pool capacity. Check ClientTimeout, TCPConnector and WebSocket usage."
    ],
    requests: [
      "Keep synchronous code synchronous. Start with one module and preserve Session reuse, request arguments, redirects, cookies and authentication.",
      "Check implicit timeouts, certificate trust, text decoding, status checks and exception handlers. Preserve explicit verification and timeout choices.",
      "Inspect custom HTTPAdapter subclasses, urllib3 types, direct raw reads, and Requests plugins. Verify compatibility before replacing adapters or extensions."
    ]
  };
  picker.setAttribute("role","tablist");
  for (const tab of tabs) {
    const panel = document.getElementById(tab.hash.slice(1));
    tab.setAttribute("role","tab");
    tab.setAttribute("aria-controls",panel.id);
    panel.setAttribute("role","tabpanel");
    panel.setAttribute("aria-labelledby",tab.id);
    tab.onclick = event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button) return;
      event.preventDefault();
      if (location.hash !== tab.hash) history.pushState(null,"",tab.hash);
      select(panel);
    };
    tab.onkeydown = event => {
      const index = tabs.indexOf(tab);
      const next = {ArrowRight:index+1, ArrowLeft:index-1, Home:0, End:tabs.length-1}[event.key];
      if (next === undefined) return;
      event.preventDefault();
      const target = tabs[(next+tabs.length)%tabs.length];
      target.focus({preventScroll:true});
      target.click();
    };
  }
  function select(panel) {
    for (const item of panels) item.hidden = item !== panel;
    for (const tab of tabs) {
      const active = tab.hash === "#"+panel.id;
      tab.setAttribute("aria-selected",active);
      tab.tabIndex = active ? 0 : -1;
    }
    for (const link of toc) {
      const heading = document.getElementById(link.hash.slice(1));
      if (heading?.closest(".migration-path")) link.closest("li").hidden = !panel.contains(heading);
    }
    const name = document.getElementById("pick-"+panel.id).textContent.trim();
    const text = [
      "Migrate "+name+" to Niquests. Check versions, wrappers, call sites and tests. Preserve caller behavior.",
      instructions[panel.id].map(line => "- "+line).join("\n"),
      "Update dependencies. Keep the concurrency model. Test both clients against the same local server for success, redirects, errors, timeouts and streaming. Report differences and test results.",
      "Migration guide: "+guide+"#"+panel.id
    ].join("\n\n");
    prompt.textContent = text;
    for (const button of [copy,pageCopy]) {
      button.dataset.copy = text;
      button.dataset.action = "migrate-"+panel.id;
    }
  }
  function followLink() {
    const target = document.getElementById(location.hash.slice(1));
    // The original /dev/migrate/ guide was for Requests.
    const panel = target?.closest(".migration-path") || document.getElementById("requests");
    const wasHidden = panel.hidden;
    select(panel);
    if (wasHidden && target && target !== panel) target.scrollIntoView();
  }
  preview.onclick = () => {
    prompt.hidden = !prompt.hidden;
    preview.setAttribute("aria-expanded",String(!prompt.hidden));
  };
  addEventListener("hashchange",followLink);
  followLink();
})();
