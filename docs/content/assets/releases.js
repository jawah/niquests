(() => {
  const panel = document.querySelector(".history");
  const controls = panel.querySelector(".release-controls");
  const input = controls.querySelector("input");
  const picker = controls.querySelector("select");
  const security = controls.querySelector("button");
  const navigation = panel.querySelector("aside");
  const count = panel.querySelector(".history-count");
  const clear = panel.querySelector(".clear-filters");
  const all = [...panel.querySelectorAll(".release")];
  const years = new Map();
  const links = new Map();
  for (const section of all) {
    const {version, date} = section.dataset;
    const year = date==="Unreleased" ? date : date.slice(0,4);
    if (!years.has(year)) {
      const group = document.createElement("details");
      group.open = !years.size;
      const title = document.createElement("summary");
      title.textContent = year;
      group.append(title);
      navigation.append(group);
      const options = document.createElement("optgroup");
      options.label = year;
      picker.append(options);
      years.set(year,{group,options});
    }
    const {group,options} = years.get(year);
    const link = document.createElement("a");
    link.href = "#v"+version;
    link.textContent = version;
    group.append(link);
    links.set(section, link);
    options.append(new Option(version+" · "+date,link.hash));
  }
  function filter() {
    const term = input.value.toLowerCase().trim();
    const secure = security.getAttribute("aria-pressed") === "true";
    let showing = 0;
    const filtered = Boolean(term || secure);
    for (const section of all) {
      let visible = false;
      const match = (section.dataset.version + " " + section.dataset.date).toLowerCase().includes(term);
      for (const group of section.querySelectorAll(".changes")) {
        const name = group.dataset.label.toLowerCase();
        const allowed = !secure || name.includes("security");
        const category = match || name.includes(term);
        for (const row of group.querySelectorAll(":scope > ul > li,:scope > p,:scope > .highlight")) {
          row.hidden = !category && !row.textContent.toLowerCase().includes(term);
        }
        group.hidden = !allowed || !(category || group.textContent.toLowerCase().includes(term));
        if (!group.hidden) visible = true;
      }
      section.hidden = !visible;
      links.get(section).hidden = !visible;
      if (visible) showing++;
    }
    for (const {group} of years.values()) {
      group.hidden = !group.querySelector("a:not([hidden])");
      group.open = filtered ? !group.hidden : group===navigation.querySelector("details");
    }
    navigation.scrollTop = 0;
    clear.hidden = !filtered;
    count.textContent = showing
      ? showing + (filtered ? " matching release" : " release") + (showing===1 ? "" : "s")
      : "No matching releases";
  }
  function reset() {
    input.value = "";
    security.setAttribute("aria-pressed","false");
    filter();
  }
  function jump() {
    const node = document.getElementById(location.hash.slice(1));
    if (!node) return;
    if (node.closest("[hidden]")) {
      reset();
    }
    const version = node.closest(".release")?.dataset.version;
    if (!version) return;
    const target = navigation.querySelector('a[href="#v'+version+'"]');
    for (const link of navigation.querySelectorAll("[aria-current]")) link.removeAttribute("aria-current");
    target.setAttribute("aria-current","true");
    target.parentElement.open = true;
    navigation.scrollTop = target.offsetTop - 60;
    node.scrollIntoView();
  }
  input.addEventListener("input",filter);
  security.onclick = () => {
    security.setAttribute("aria-pressed",security.getAttribute("aria-pressed")!=="true");
    filter();
  };
  picker.onchange = () => {
    if (!picker.value) return;
    if (location.hash === picker.value) jump();
    else location.hash = picker.value;
    picker.value = "";
  };
  clear.onclick = () => {reset(); input.focus();};
  count.textContent = all.length+" releases";
  controls.hidden=false;
  window.addEventListener("hashchange",jump);
  if(location.hash) document.fonts.ready.then(jump);
})();
