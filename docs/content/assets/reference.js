(() => {
  const article = document.querySelector("article.md-typeset");
  const template = document.getElementById("symbol-tools");
  if (template) {
    // All destinations come from the same introspection pass as the reference pages.
    const root = new URL("../", document.currentScript.src);
    const intro = article.querySelector("h1 + p");
    const groups = document.createElement("div");
    groups.className = "api-groups";
    for (const title of article.querySelectorAll("h2")) {
      const group = document.createElement("section");
      group.append(title, title.nextElementSibling);
      groups.append(group);
    }
    intro.after(groups);
    const tools = template.content.cloneNode(true);
    const text = tools.querySelector("input"), types = tools.querySelector("select");
    const output = tools.querySelector(".symbol-results"), status = tools.querySelector(".symbol-count");
    status.textContent = "Loading symbols…";
    text.disabled = types.disabled = true;
    groups.before(tools);
    fetch(new URL("api.json", root)).then(response => response.json()).then(({symbols}) => {
      const entries = Object.entries(symbols);
      for (const kind of [...new Set(entries.map(([,info])=>info.kind))].sort()) {
        types.add(new Option(kind[0].toUpperCase()+kind.slice(1),kind));
      }
      const url = new URL(location.href);
      text.value = url.searchParams.get("q") || "";
      types.value = url.searchParams.get("kind") || "";
      function filter() {
        const query = text.value.toLowerCase().trim().replace(/\(\)$/, "");
        const active = Boolean(query || types.value);
        output.hidden = !active;
        groups.hidden = active;
        output.replaceChildren();
        const matches = active ? entries.filter(([name,info]) =>
          (!types.value || types.value===info.kind) && name.toLowerCase().includes(query)
        ) : entries;
        status.textContent = matches.length
          ? matches.length + (matches.length===1 ? " symbol" : " symbols")
          : "No symbols found. Try a shorter name or choose All types.";
        if (!active) return;
        const rank = name => name.toLowerCase().split(".").pop()===query ? 0 :
          name.toLowerCase().replace(/^niquests\./,"").startsWith(query) ? 1 : 2;
        matches.sort(([a],[b]) => rank(a)-rank(b));
        for (const [name,info] of matches) {
          const link = document.createElement("a");
          const code = document.createElement("code"), kind = document.createElement("span");
          link.href = new URL(info.href,root);
          code.textContent = name;
          kind.textContent = info.kind;
          link.append(code,kind);
          output.append(link);
        }
      }
      function update() {
        for (const [key,value] of [["q",text.value],["kind",types.value]]) {
          if (value) url.searchParams.set(key,value);
          else url.searchParams.delete(key);
        }
        url.hash = "";
        history.replaceState(history.state,"",url);
        filter();
      }
      text.oninput = types.onchange = update;
      text.onkeydown = event => {
        if (event.key==="Enter") output.querySelector("a")?.click();
      };
      // The table of contents links point to the unfiltered topic list.
      document.addEventListener("click", event => {
        if (event.target.closest('.md-nav--secondary a[href^="#"]')) {
          text.value = types.value = "";
          update();
        }
      });
      text.disabled = types.disabled = false;
      filter();
    }).catch(() => {
      text.closest("search").remove();
      status.textContent = "Symbol search is unavailable. Browse by topic below.";
    });
    return;
  }
  for (const heading of article.querySelectorAll("h3[data-kind]")) {
    const owner = heading.id.slice(0,heading.id.lastIndexOf("."));
    if (!document.getElementById(owner)) continue;
    const parent = document.createElement("a");
    parent.href = "#"+owner;
    parent.textContent = owner.split(".").pop()+".";
    heading.querySelector("code").prepend(parent,document.createElement("wbr"));
  }
  // Let narrow screens wrap a qualified name at a module boundary.
  for (const code of article.querySelectorAll("h2[data-kind] > code")) {
    if (!code.textContent.includes(".")) continue;
    const parts = code.textContent.split(".");
    code.replaceChildren(parts.shift());
    for (const part of parts) code.append(".",document.createElement("wbr"),part);
  }
  const target = document.getElementById(location.hash.slice(1));
  for (const block of article.querySelectorAll(".signature")) {
    const code = block.querySelector("code").textContent.trim();
    if (!code.includes("\n")) continue;
    const details = document.createElement("details"), summary = document.createElement("summary");
    details.className = "api-signature";
    summary.textContent = "Signature";
    const returns = code.match(/\) -> (.+)$/);
    if (returns) {
      const type = document.createElement("code");
      type.textContent = "→ " + returns[1];
      summary.append(type);
    }
    block.before(details);
    details.append(summary,block);
    if (target && block.contains(target)) details.open = true;
  }
  for (const list of article.querySelectorAll(".api-parameters")) {
    const rows = [...list.querySelectorAll(".api-param")];
    if (rows.length < 8) continue;
    const search = document.createElement("input");
    search.type = "search";
    search.placeholder = "Filter parameters";
    search.setAttribute("aria-label", search.placeholder);
    const count = list.querySelector("summary span");
    count.setAttribute("aria-live","polite");
    list.querySelector(".param-head").before(search);
    search.oninput = () => {
      const term = search.value.toLowerCase().trim();
      for (const row of rows) row.hidden = !row.querySelector("code").textContent.toLowerCase().includes(term);
      count.textContent = term ? rows.filter(row => !row.hidden).length+" / "+rows.length : rows.length;
    };
  }
  function showParameter() {
    const row = document.getElementById(location.hash.slice(1));
    if (!row?.classList.contains("api-param")) return;
    const group = row.closest(".api-parameters");
    if (row.hidden) {
      const filter = group.querySelector("input");
      filter.value = "";
      filter.oninput();
    }
    group.open = row.open = true;
    row.scrollIntoView({block:"start"});
  }
  window.addEventListener("hashchange", showParameter);
  showParameter();
})();
