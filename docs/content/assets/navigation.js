(() => {
  const root = new URL("../",document.currentScript.src);
  const moved = document.getElementById("moved-headings");
  if (moved) {
    const targets = JSON.parse(moved.textContent);
    function followBookmark() {
      const key = location.hash.slice(1);
      if (!Object.hasOwn(targets,key)) return;
      const target = new URL(targets[key],root);
      target.search = location.search;
      location.replace(target);
    }
    followBookmark();
    addEventListener("hashchange",followBookmark);
  }
  // Keep the desktop tree in place when following links in the same tab.
  const sidebar = document.querySelector(".md-sidebar--primary .md-sidebar__scrollwrap");
  if (sidebar && matchMedia("(min-width:76.25em)").matches) {
    const key = "niquests-nav:"+root.pathname;
    const groups = [...sidebar.querySelectorAll(".md-nav--primary > ul > li > input.md-nav__toggle")];
    try {
      const state = JSON.parse(sessionStorage.getItem(key));
      if (state) {
        for (const group of groups) {
          if (state.open.includes(group.id)) group.checked = true;
        }
        // Restoring on pageshow + requestAnimationFrame exposes the top of
        // the tree for a frame. Restore during parsing, before the first paint.
        function restorePosition() {
          sidebar.scrollTop = state.top;
          const active = sidebar.querySelector("a.md-nav__link--active");
          if (!active) return;
          const bounds = sidebar.getBoundingClientRect();
          const link = active.getBoundingClientRect();
          if (link.top < bounds.top) sidebar.scrollTop += link.top - bounds.top - 8;
          else if (link.bottom > bounds.bottom) sidebar.scrollTop += link.bottom - bounds.bottom + 8;
        }
        restorePosition();
        // The theme also positions the active link when it sets the final height.
        const sizing = new MutationObserver(() => {
          if (!sidebar.style.height) return;
          sizing.disconnect();
          restorePosition();
        });
        sizing.observe(sidebar,{attributes:true,attributeFilter:["style"]});
      }
    } catch {}
    addEventListener("pagehide",()=>{
      if (!sidebar.offsetWidth || !matchMedia("(min-width:76.25em)").matches) return;
      const open = groups.filter(group=>group.checked).map(group=>group.id);
      try { sessionStorage.setItem(key,JSON.stringify({top:sidebar.scrollTop,open})); } catch {}
    });
  }
  const article = document.querySelector("article");
  const source = document.querySelector('link[type="text/markdown"]');
  const guide = source && /\/markdown\/(guide|user|dev|tools|cookbook)\//.test(source.href);
  const search = document.querySelector(".md-search__button");
  const missing = document.querySelector(".missing-page button");
  if (missing) missing.onclick=()=>search?.click();
  const nav = document.querySelector(".md-header__inner");
  async function githubStars() {
    const stars = nav.querySelector(".repo-stars");
    if (!stars?.offsetWidth || navigator.globalPrivacyControl) return;
    const key = "niquests-github-stars";
    const now = Date.now();
    const show = count => {
      const label = count.toLocaleString("en-US");
      stars.querySelector("span").textContent = label;
      stars.setAttribute("aria-label",label+" GitHub stars");
    };
    try {
      const cached = JSON.parse(localStorage.getItem(key) || "{}");
      if (Number.isSafeInteger(cached.count) && cached.count > 0) show(cached.count);
      if (cached.refresh > now || !navigator.onLine) return;
      // Avoid retrying on each page while GitHub is unavailable or rate-limiting us.
      cached.refresh = now + 30*60*1000;
      localStorage.setItem(key,JSON.stringify(cached));
      const response = await fetch("https://api.github.com/repos/jawah/niquests", {
        credentials:"omit", referrerPolicy:"no-referrer", signal:AbortSignal.timeout(4000)
      });
      if (!response.ok) return;
      const {stargazers_count: count} = await response.json();
      if (!Number.isSafeInteger(count) || count <= 0) return;
      show(count);
      localStorage.setItem(key,JSON.stringify({count,refresh:now+6*60*60*1000}));
    } catch {} // Keep the last known count if storage or the network is unavailable.
  }
  githubStars();
  const hero = document.querySelector(".intro h1");
  if (hero) {
    const watch = () => {
      nav.classList.toggle("at-hero",hero.getBoundingClientRect().bottom > nav.getBoundingClientRect().bottom);
    };
    watch();
    addEventListener("scroll",watch,{passive:true});
    addEventListener("resize",watch);
  }
  const directory = nav.querySelector(".tool-directory");
  const closeDirectory = event => {
    if (directory.open && !directory.contains(event.target)) directory.open=false;
  };
  document.addEventListener("click",closeDirectory);
  document.addEventListener("focusin",closeDirectory);
  document.addEventListener("keydown",event=>{
    if (directory.open && event.key==="Escape") {
      directory.open=false;
      directory.querySelector("summary").focus();
    }
  });
  // Store only public guide routes. Never persist search terms or tool inputs.
  const recentKey="niquests-recent:"+root.pathname;
  try {
    const visited=JSON.parse(localStorage.getItem(recentKey) || "[]");
    const path=location.pathname.slice(root.pathname.length);
    const previous=visited.filter(p=>p!==path && /^(guide|user|dev)\/[\w-]+\/$/.test(p));
    const template=document.querySelector("#quick-actions").content;
    for (const route of previous.slice(0,3).reverse()) {
      const url=new URL(route,root).href;
      const link=[...document.querySelectorAll(".md-nav--primary a[href]")].find(a=>a.href===url);
      if (!link) continue;
      const recent=template.querySelector('a[href*="community/updates/"]').cloneNode(true);
      recent.href=url;
      recent.lastChild.textContent="Recent · "+link.textContent.trim();
      template.querySelector(".quick-actions").prepend(recent);
    }
    if (/^(guide|user|dev)\/[\w-]+\/$/.test(path)) {
      localStorage.setItem(recentKey,JSON.stringify([path,...previous].slice(0,4)));
    }
  } catch {}

  // Zensical owns the search dialog and the result list. Only show shortcuts
  // when its query is empty or the reader explicitly asks for a command.
  let searchDialog;
  function closeSearch() {
    if (searchDialog?.open) searchDialog.querySelector('button[aria-label="Close search"]')?.click();
  }
  // WebKit can restore a modal and its scroll lock from the back/forward cache.
  addEventListener("pageshow",event=>{
    if (!event.persisted) return;
    closeSearch();
    for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  });
  function addActions(field) {
    const shadow=field.getRootNode();
    const list=shadow.getElementById(field.getAttribute("aria-controls"));
    const dialog=field.closest("dialog");
    if (!dialog || !list || shadow.querySelector(".quick-actions")) return;
    searchDialog=dialog;
    const commands=document.getElementById("quick-actions").content.cloneNode(true).firstElementChild;
    const style=document.createElement("style");
    style.textContent=`
      .quick-actions {overflow:auto;padding:14px;font:550 15px/1.45 Jakarta,sans-serif;color:var(--ink)}
      .quick-actions:not([hidden])+* {display:none}
      .quick-actions::before {content:attr(data-caption);display:block;color:var(--muted);padding:4px 12px 9px;font-size:13px}
      .quick-actions a:not([hidden]) {display:flex;align-items:center;gap:14px;text-decoration:none;padding:11px 12px;border-radius:8px;cursor:pointer;color:inherit}
      .quick-actions svg {width:19px;height:19px;color:var(--accent)}
      .quick-actions a:hover,.quick-actions [aria-selected=true] {background:var(--inset);color:var(--accent)}
      .quick-actions::after {content:"↑ ↓   Choose     ↵   Open     ?   Keyboard shortcuts";display:block;white-space:pre-wrap;padding:14px 12px 2px;color:var(--muted);font-size:12px}
      @media(max-width:480px){.quick-actions {padding:8px;font-size:14px}}
    `;
    shadow.append(style);
    const host=list.parentElement;
    commands.id="quick-actions";
    host.before(commands);
    const options=[...commands.children];
    const builder=options.find(action=>action.href.endsWith("/tools/session/"));
    const sections={
      http:"configure protocols http multiplexing", dns:"dns resolver ipv4 ipv6 happy eyeballs",
      tls:"build a tls configuration certificates ech", timeouts:"timeouts and retries", pools:"pools and keep-alive"
    };
    let index=-1;
    options.forEach((action,i)=>{
      action.id="quick-"+i;
      action.onclick=()=>{
        if (!action.href) {
          const install=document.querySelector(".install");
          window.niquestsDocs.copy(install?.dataset.copy || "pip install niquests",action);
        }
        closeSearch();
      };
    });
    function update() {
      const q=field.value.trim();
      commands.hidden=Boolean(q && !q.startsWith(">"));
      field.setAttribute("aria-controls",commands.hidden ? list.id : commands.id);
      index=-1;
      field.removeAttribute("aria-activedescendant");
      if (commands.hidden) return;
      const filter=q.slice(1).trim().toLowerCase();
      for (const action of options) {
        action.setAttribute("aria-selected","false");
        action.hidden=!action.textContent.toLowerCase().includes(filter);
      }
      if (builder) {
        const section=builder.hidden && Object.keys(sections).find(key=>sections[key].includes(filter));
        builder.search=section ? "?section="+section : "";
        if (section) builder.hidden=false;
      }
      commands.dataset.caption=options.every(a=>a.hidden) ? "No matching command" : "Quick actions · Type > to filter";
      commands.scrollTop=0;
    }
    function keydown(event) {
      if (commands.hidden || event.target!==field) return;
      const matches=options.filter(a=>!a.hidden);
      if (event.key==="?") {
        closeSearch();
        shortcuts.showModal();
      } else if (event.key==="Enter" && matches.length) {
        matches[Math.max(index,0)].click();
      } else if (["ArrowDown","ArrowUp"].includes(event.key) && matches.length) {
        const step=event.key==="ArrowUp"?-1:1;
        index=index===-1 && step<0 ? matches.length-1 : (index+step+matches.length)%matches.length;
        matches.forEach((a,i)=>a.setAttribute("aria-selected",String(i===index)));
        field.setAttribute("aria-activedescendant",matches[index].id);
        matches[index].scrollIntoView({block:"nearest"});
      } else return;
      event.stopImmediatePropagation();
      event.preventDefault();
    }
    shadow.addEventListener("keydown",keydown,true);
    field.addEventListener("input", update);
    field.addEventListener("focus", update);
    update();
  }
  // Support search.html?q=… bookmarks. The search field lives in a shadow root.
  const legacySearch = location.hash === "#__search";
  let initialQuery = legacySearch && new URLSearchParams(location.search).get("q");
  document.addEventListener("focusin",event=>{
    const field=event.target.shadowRoot?.activeElement;
    if (!field?.matches('input[name="search"]')) return;
    addActions(field);
    if (initialQuery) {
      field.value = initialQuery;
      initialQuery = null;
      field.dispatchEvent(new Event("input", {bubbles:true}));
    }
  });
  if (legacySearch) addEventListener("load",()=>search?.click(),{once:true});

  const shortcuts=document.createElement("dialog");
  shortcuts.className="nq-shortcuts";
  shortcuts.setAttribute("aria-label","Keyboard shortcuts");
  shortcuts.innerHTML=`<form method="dialog"><strong>Keyboard shortcuts</strong><button aria-label="Close">×</button></form>
    <dl><dt>Search documentation</dt><dd>⌘ / Ctrl + K</dd>
    <dt>Filter actions in search</dt><dd>&gt;</dd>
    <dt>Run focused Python example</dt><dd>⌘ / Ctrl + Enter</dd>
    <dt>Recall a console command</dt><dd>↑ ↓</dd>
    <dt>Show keyboard shortcuts</dt><dd>?</dd>
    <dt>Close a dialog</dt><dd>Esc</dd></dl>`;
  document.body.append(shortcuts);
  document.addEventListener("keydown",event=>{
    if (event.key==="Escape") document.querySelector(".symbol-tip")?.remove();
    if (event.key==="?" && !event.ctrlKey && !event.metaKey && !event.altKey &&
        !document.querySelector("dialog[open]") && !event.target.matches("input,textarea,[contenteditable]") &&
        !event.target.shadowRoot?.activeElement) {
      event.preventDefault();
      shortcuts.showModal();
    }
  });

  if (!guide || !article) return;
  const progress=document.createElement("div");
  progress.className="reading-progress";
  document.querySelector(".md-header").append(progress);
  function measure() {
    const rect=article.getBoundingClientRect();
    progress.hidden=rect.height<innerHeight*2;
    const fraction=-rect.top/Math.max(rect.height-innerHeight,1);
    progress.style.transform=`scaleX(${Math.min(1,Math.max(0,fraction))})`;
  }
  new ResizeObserver(measure).observe(article);
  addEventListener("scroll",measure,{passive:true});
  addEventListener("resize",measure);
  const tip=document.createElement("div");
  tip.className="symbol-tip";
  tip.role="tooltip";
  function preview(link,label,description) {
    tip.replaceChildren();
    const title=document.createElement("strong");
    title.textContent=label+" ↗";
    tip.append(title,description);
    document.body.append(tip);
    const rect=link.getBoundingClientRect();
    tip.style.left=Math.min(innerWidth-tip.offsetWidth-12,Math.max(12,rect.left))+"px";
    tip.style.top=(rect.bottom+tip.offsetHeight+12>innerHeight ? rect.top-tip.offsetHeight-8 : rect.bottom+8)+"px";
  }
  fetch(new URL("previews.json",root)).then(r=>r.json()).then(index=>{
    for (const code of article.querySelectorAll("p code, li code, td code")) {
      if (code.closest("pre,a,button,.lab,.highlight")) continue;
      if (/^[a-z]+$/.test(code.textContent) && !code.closest("td")) continue;
      const name="niquests."+code.textContent.replace(/^niquests\./,"").replace(/\(\)$/,"");
      if (!index[name]) continue;
      const [path,description]=index[name];
      const link=document.createElement("a");
      link.className="api-inline";
      link.href=new URL(path,root);
      code.before(link);
      link.append(code);
      link.onmouseenter=link.onfocus=()=>preview(link,name,description);
      link.onmouseleave=link.onblur=()=>tip.remove();
    }
  }).catch(()=>{}); // Inline code is still readable offline.
  addEventListener("scroll",()=>tip.remove(),{passive:true});
})();
