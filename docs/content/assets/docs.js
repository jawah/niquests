(() => {
  const page = location.pathname;
  function track(event, params = {}) {
    // The Zensical provider initializes dataLayer only for the production hostname.
    if (!window.dataLayer) return;
    function gtag() { window.dataLayer.push(arguments); }
    gtag("event", event, {page_path: page, ...params});
  }
  async function copy(value, button) {
    const previous = button.getAttribute("aria-label") || button.textContent;
    let message;
    try {
      await navigator.clipboard.writeText(value);
      message = "Copied";
      track("code_copy", {section_id: button.dataset.action || previous.trim()});
    } catch {
      message = "Copy unavailable";
    }
    const toast = document.createElement("span");
    toast.className = "nq-toast";
    toast.setAttribute("role","status");
    toast.textContent = message;
    document.body.append(toast);
    setTimeout(() => toast.remove(), 1700);
  }
  function download(name, body) {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([body], {type:"text/plain"}));
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 5000);
  }
  const root = new URL("../", document.currentScript.src);
  const workbench = document.getElementById("workbench");
  if (workbench) workbench.append(document.getElementById("interactive-template").content);
  function node(tag, value) {
    const el = document.createElement(tag);
    el.textContent = value;
    return el;
  }
  function choices(container, change, initial=0) {
    const buttons=[...container.children];
    function select(i) {
      buttons.forEach((b,j)=>b.setAttribute("aria-pressed",i===j));
      change(i);
    }
    buttons.forEach((b,i)=>b.onclick=()=>select(i));
    select(initial);
  }
  window.niquestsDocs = {copy, download, track, root, workbench, node, choices};
  const topics = document.querySelector("#topic-icons")?.content;
  for (const link of document.querySelectorAll(".md-nav--primary > .md-nav__list > li > .md-nav__link")) {
    const title = link.querySelector(".md-ellipsis")?.textContent.trim();
    const icon = topics?.querySelector(`[data-topic="${CSS.escape(title)}"]`);
    if (icon) link.prepend(icon.cloneNode(true));
  }
  const actions = document.querySelector(".page-tools");
  const path = document.querySelector(".md-path");
  const contents = document.querySelector(".contents-toggle");
  const checkbox = document.querySelector(".md-sidebar--secondary:not([hidden]) #__toc");
  if (contents && checkbox && document.querySelector(".md-sidebar--secondary .md-nav__list a")) {
    const menu = document.querySelector(".md-sidebar--secondary .md-sidebar__inner");
    menu.id = "section-links";
    contents.setAttribute("aria-controls", menu.id);
    contents.hidden = false;
    function showSections(open) {
      checkbox.checked = open;
      contents.setAttribute("aria-expanded", String(open));
    }
    contents.onclick = event => {
      // The theme treats a click outside its original sidebar as a dismissal.
      event.stopPropagation();
      if (actions?.querySelector('[aria-expanded="true"]')) actions.querySelector(".more-tools").click();
      showSections(!checkbox.checked);
      if (checkbox.checked && event.detail===0) menu.querySelector("a:not([hidden] a)")?.focus({preventScroll:true});
    };
    document.addEventListener("click", event => {
      if (checkbox.checked && !contents.contains(event.target) &&
          (!menu.contains(event.target) || event.target.closest("a"))) showSections(false);
    });
    document.addEventListener("keydown", event => {
      if (event.key==="Escape" && checkbox.checked) {
        showSections(false);
        contents.focus();
      }
    });
  }
  if (actions && path) {
    // Zensical links a nested section to its first recipe. Go to the category instead.
    if (/\/cookbook\/[^/]+\/$/.test(page)) {
      const group = path.querySelector(".md-path__item:last-child");
      const category = group.querySelector("a");
      group.classList.add("recipe-category");
      category.href = new URL("cookbook/#"+category.textContent.trim().toLowerCase().replaceAll(" ","-"), root);
    }
    path.append(actions);
    actions.hidden = false;
    const toggle = actions.querySelector(".more-tools");
    const menu = actions.querySelector("#page-actions");
    // Keep the menu in the tab order but render it above all clipping ancestors.
    if (menu.showPopover) menu.popover = "manual";
    function showMenu(open) {
      if (open) toggle.focus({preventScroll:true});
      else menu.hidePopover?.();
      menu.hidden = !open;
      toggle.setAttribute("aria-expanded", String(open));
      if (open && menu.showPopover) {
        const anchor = actions.getBoundingClientRect();
        menu.style.top = anchor.bottom + 10 + "px";
        menu.style.maxHeight = Math.max(0, innerHeight - anchor.bottom - 18) + "px";
        menu.showPopover();
        menu.style.left = Math.max(8, anchor.right - menu.offsetWidth) + "px";
      }
    }
    function dismiss() {
      if (!menu.hidden) showMenu(false);
    }
    addEventListener("scroll", dismiss, {passive:true});
    addEventListener("resize", dismiss);
    toggle.onclick = () => showMenu(menu.hidden);
    document.addEventListener("click", event => {
      if (!toggle.contains(event.target)) dismiss();
    });
    document.addEventListener("focusin", event => {
      if (!actions.contains(event.target)) dismiss();
    });
    actions.onkeydown = event => {
      if (event.key === "Escape" && !menu.hidden) {
        dismiss();
        toggle.focus();
      }
    };
  }
  const options = document.querySelector(".install-options");
  if (options) {
    const install = document.querySelector(".install");
    function select(button) {
      const command = button.dataset.command;
      install.dataset.copy = command;
      install.setAttribute("aria-label", "Copy " + command);
      install.querySelector("code").textContent = command;
      for (const choice of options.children) choice.setAttribute("aria-pressed", choice === button);
    }
    options.onclick = event => {
      const button = event.target.closest("button");
      if (button) select(button);
    };
    options.hidden = false;
  }
  for (const table of document.querySelectorAll("article table")) {
    const headings = [...table.querySelectorAll("thead th")];
    if (headings.length < 3 && !table.closest(".migration-path")) continue;
    table.classList.add("responsive-table");
    for (const row of table.querySelectorAll("tbody tr")) {
      [...row.cells].forEach((cell,i) => {
        cell.dataset.label = headings[i].textContent;
        const value = document.createElement("div");
        value.append(...cell.childNodes);
        cell.append(value);
      });
    }
  }
  const icons = document.querySelector("#article-icons")?.content;
  if (icons) {
    for (const link of document.querySelectorAll("article a[data-icon]")) {
      const icon = icons.querySelector(`[data-guide="${link.dataset.icon}"]`);
      const title = link.querySelector("strong") || link;
      if (icon) title.prepend(icon.cloneNode(true));
      if (title === link) link.closest("ul").classList.add("guide-list");
    }
  }
  const catalog = document.querySelector("#extension-catalog, #recipes");
  if (catalog) {
    const cookbook = catalog.id === "recipes";
    catalog.prepend(document.getElementById(cookbook ? "recipe-tools" : "extension-tools").content);
    const query = catalog.querySelector("input");
    const filters = [...catalog.querySelectorAll("select")];
    const reset = catalog.querySelector("button");
    const count = catalog.querySelector("[role=status]");
    const normalize = text => text.toLowerCase().replace(/[-_]+/g, " ");
    const entries = [...catalog.querySelectorAll("li, tbody tr")].map(el=>{
      if (cookbook) {
        const link = el.querySelector("a");
        const tags = [link.querySelector("em").textContent.split(" · ")[0], link.querySelector("code").textContent];
        return {el, tags, text:normalize(el.innerText+" "+link.getAttribute("href"))};
      }
      const status = el.cells ? el.cells[2].textContent.trim() : "Built for Niquests";
      if (el.cells) el.cells[2].firstElementChild.dataset.support = status;
      return {el, tags:[status], text:normalize(el.innerText+" "+status+" "+(el.cells ? "Requests" : "Niquests"))};
    });
    function filter() {
      const terms = normalize(query.value.trim()).split(/\s+/);
      let total = 0;
      for (const {el, text, tags} of entries) {
        el.hidden = filters.some((field,i)=>field.value && field.value !== tags[i]) || !terms.every(term=>text.includes(term));
        if (!el.hidden) total++;
      }
      for (const section of catalog.querySelectorAll("section")) {
        section.hidden = !section.querySelector("li:not([hidden]), tbody tr:not([hidden])");
      }
      reset.disabled = !query.value && filters.every(field=>!field.value);
      const label = cookbook ? "examples" : "extensions";
      count.textContent = total ? `${total} of ${entries.length} ${label}` : "No matches. Try another search or reset the filters.";
    }
    query.oninput = filter;
    for (const field of filters) field.onchange = filter;
    reset.onclick = () => {
      query.value = "";
      for (const field of filters) field.value = "";
      filter();
      query.focus();
    };
    filter();
  }
  const skill = document.querySelector("#skill-tools")?.content;
  if (skill) {
    document.querySelector(".skill-download").prepend(skill.querySelector("svg"));
    for (const example of document.querySelectorAll("article blockquote")) {
      const button = skill.querySelector(".prompt-copy").cloneNode(true);
      button.onclick = () => copy(example.querySelector("p").textContent, button);
      example.classList.add("example-prompt");
      example.append(button);
    }
  }
  const tools = document.querySelector("#command-tools")?.content;
  if (tools) {
    // Keep Zensical's linked tabs so one choice updates every installation example.
    const addCopy = (container, code, label = "Copy command") => {
      const button = tools.querySelector(".command-copy").cloneNode(true);
      button.setAttribute("aria-label", label);
      button.title = label;
      button.onclick = () => copy(code().textContent.trimEnd(), button);
      container.append(button);
    };
    for (const set of document.querySelectorAll("article .tabbed-set")) {
      const labels = [...set.querySelectorAll(":scope > .tabbed-labels > label")];
      const installer = set.closest("#skill-install");
      if (installer) {
        const agents = skill.querySelector(".agent-options");
        const target = skill.querySelector(".skill-target");
        const items = [...installer.querySelectorAll("li")];
        const folders = items.map(item=>item.querySelector("code").textContent);
        items.forEach((item,i)=>agents.children[i].append(item.querySelector("strong").textContent));
        installer.querySelector("ul").replaceWith(agents);
        installer.querySelector("p").remove();
        installer.querySelector(".skill-download").before(target);
        set.classList.add("package-command","terminal");
        skill.querySelectorAll(".system-icon").forEach((icon,i)=>(labels[i].querySelector("a") || labels[i]).prepend(icon));
        const code = [...set.querySelectorAll("pre > code")];
        const lines = code.map(block=>{
          const line = block.textContent.trimEnd();
          // A local preview can install its unpublished archives too.
          return ["127.0.0.1","localhost"].includes(root.hostname)
            ? line.replace(/https:\/\/\S+\/niquests-skill\./,root.href+"niquests-skill.") : line;
        });
        choices(agents,i=>{
          code.forEach((block,j)=>block.textContent=lines[j].replaceAll(folders[0],folders[i]));
          target.querySelector("code").textContent=folders[i]+"/niquests/SKILL.md";
        });
        addCopy(set,()=>code[labels.findIndex(label=>label.control.checked)],"Copy install command");
        continue;
      }
      const commands = set.querySelectorAll(".language-sh pre > code");
      if (commands.length === 2 && labels.length === 2 && tools.querySelector(".system-icon")) {
        set.classList.add("package-command","terminal");
        tools.querySelectorAll(".system-icon").forEach((icon,i)=>
          (labels[i].querySelector("a") || labels[i]).prepend(icon.cloneNode(true)));
        addCopy(set,()=>commands[labels.findIndex(label=>label.control.checked)]);
        continue;
      }
      if (commands.length !== 4 || labels.map(label=>label.textContent.trim()).join("|") !== "pip|uv|PDM|Poetry") continue;
      set.classList.add("package-command");
      const icons = tools.querySelectorAll(".manager-icon");
      labels.forEach((label, index) => {
        const icon = icons[index].cloneNode(true);
        icon.querySelector("title")?.remove();
        (label.querySelector("a") || label).prepend(icon);
      });
      addCopy(set, () => commands[labels.findIndex(label=>label.control.checked)]);
    }
    for (const box of document.querySelectorAll("article .language-sh.highlight")) {
      if (box.closest(".tabbed-set")) continue;
      box.classList.add("terminal");
      box.prepend(tools.querySelector(".terminal-bar").cloneNode(true));
      addCopy(box, () => box.querySelector("code"));
    }
  }
  const source = document.querySelector('link[type="text/markdown"]');
  function agentContext(note) {
    const version = document.querySelector('meta[name="niquests-version"]').content;
    const url = new URL(document.querySelector('link[rel="canonical"]').href);
    const target = document.querySelector("article :target");
    const title = document.querySelector("article h1").textContent.replace(/¶$/, "").trim();
    const lines = [`Niquests ${version} · ${title}`, note];
    if (target) url.hash = target.id;
    // Include only the linked public symbol. Never copy editor input or URL parameters.
    if (target?.hasAttribute("data-kind")) {
      lines.push(target.id);
      for (let node=target.nextElementSibling; node && !node.matches("h2,h3,h4"); node=node.nextElementSibling) {
        if (node.matches(".signature,.api-signature")) {
          lines.push(node.querySelector("pre code").textContent.trim().replace(/\s+/g," "));
          break;
        }
      }
    } else if (target?.matches(".api-param")) {
      const [name, type, value] = target.querySelector("summary").children;
      const annotation = type.textContent ? ": " + type.textContent : "";
      const suffix = value.querySelector("code") ? " = " + value.textContent : " (" + value.textContent + ")";
      const description = target.querySelector("p").textContent.replace(/\s+/g," ").replace(/ Read the guide$/, "");
      lines.push(target.id.split("--")[0], name.textContent + annotation + suffix, description);
    }
    return [...lines, url.href].join("\n");
  }
  document.addEventListener("click", async event => {
    const el = event.target.closest("a, button");
    if (!el) return;
    if (el.dataset.copy) return copy(el.dataset.copy,el);
    if (el.matches("[data-link]")) return copy(location.href, el);
    if (el.matches("[data-agent]")) return copy(agentContext(el.dataset.agent), el);
    if (el.matches("[data-copy-page]")) {
      try {
        const response = await fetch(source.href);
        if (!response.ok) throw new Error();
        await copy(await response.text(),el);
      } catch {
        location.assign(source.href);
      }
    }
    if (el.matches(".md-clipboard")) track("code_copy", {language:el.closest("pre")?.querySelector("code")?.className});
    if (el.matches("a[href]")) {
      const link = new URL(el.href,location.href);
      if (link.origin !== location.origin) track("outbound_click", {outbound_host:link.hostname});
      else if (el.matches(".headerlink")) track("anchor_click", {section_id:link.hash});
      else if (el.closest('[data-md-type="toc"]')) track("toc_click", {section_id:link.hash});
      else if (link.pathname !== page) track("internal_nav", {target_path:link.pathname});
    }
  });
  const seen = new Set();
  const observer = new IntersectionObserver(entries => {
    for (const {target, isIntersecting} of entries) {
      if (!isIntersecting) continue;
      track("section_view",{section_id:target.id,section_title:target.textContent.slice(0,120)});
      observer.unobserve(target);
    }
  });
  document.querySelectorAll("article :is(h1,h2,h3)[id]").forEach(h => observer.observe(h));
  addEventListener("scroll", () => {
    const depth = 100 * scrollY / (document.documentElement.scrollHeight - innerHeight);
    for (const p of [25,50,75,100]) {
      if (!seen.has(p) && depth >= p-.2) {
        seen.add(p);
        track("scroll_depth",{percent_scrolled:p});
      }
    }
  },{passive:true});
  // Ask once at the end of the guide. Never include editor content in telemetry.
  const article = document.querySelector("article.md-typeset");
  if (!article || !source || /\/(api|community\/updates|playground)\//.test(page)) return;
  const heading = article.querySelector("h1");
  if (!heading) return;
  const vote = document.createElement("div");
  vote.className = "vote";
  vote.innerHTML = 'Was this helpful? <button>Yes</button><button>No</button>';
  vote.setAttribute("role","group");
  vote.setAttribute("aria-label",heading.textContent+" feedback");
  article.append(vote);
  const key = "niquests-vote:"+page+"#"+heading.id;
  function display(choice) {
    for (const button of vote.querySelectorAll("button")) button.setAttribute("aria-pressed",button.textContent===choice);
  }
  try {display(localStorage.getItem(key));} catch {}
  vote.onclick = ({target}) => {
    if (target.tagName!=="BUTTON" || target.getAttribute("aria-pressed")==="true") return;
    display(target.textContent);
    try {localStorage.setItem(key,target.textContent);} catch {}
    track("section_feedback",{section_id:heading.id,verdict:target.textContent==="Yes"?"up":"down"});
  };
})();
