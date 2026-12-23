// Response values are untrusted. Keep them out of markup, URLs and telemetry.
window.createInspector = (lab, output, hint) => {
  const panel = document.createElement("section");
  panel.className = "inspect";
  panel.setAttribute("aria-label","Response inspector");
  panel.innerHTML = `<div class="inspect-tabs" role="group" aria-label="View"></div>
    <div class="inspect-meta" hidden>
      <b></b><select aria-label="Choose a response"></select><span></span>
    </div>
    <div class="inspect-preview" hidden tabindex="0"></div>`;
  hint.before(panel);
  panel.append(hint,output);
  const tabs = panel.querySelector(".inspect-tabs");
  const meta = panel.querySelector(".inspect-meta");
  const select = meta.querySelector("select");
  const preview = panel.querySelector(".inspect-preview");
  let responses = [], current;
  function text(tag, value) {
    const node = document.createElement(tag);
    node.textContent = value;
    return node;
  }
  function pairs(entries, empty) {
    if (!entries.length) return preview.append(text("p",empty));
    const list = document.createElement("dl");
    for (const [k,v] of entries) list.append(text("dt",k),text("dd",v));
    preview.append(list);
  }
  // Expand one level at a time, even for deeply nested JSON.
  function tree(key, value, depth=0) {
    const label = key === null ? "" : key + ": ";
    if (value === null || typeof value !== "object") {
      const row = text("div",label);
      row.append(text("span",JSON.stringify(value)));
      return row;
    }
    const group = document.createElement("details");
    const keys = Object.keys(value);
    group.append(text("summary", label + (Array.isArray(value) ? "["+keys.length+"]" : "{"+keys.length+"}")));
    function expand() {
      if (!group.open || group.childElementCount>1) return;
      let start = 0;
      const more = text("button","Show more");
      more.onclick = () => {
        more.remove();
        for (const k of keys.slice(start,start+50)) group.append(tree(k,value[k],depth+1));
        start += 50;
        if (start<keys.length) group.append(more);
      };
      more.click();
    }
    group.ontoggle = expand;
    if (!depth || (depth===1 && keys.length<=8 && keys.every(k=>typeof value[k]!=="object"))) {
      group.open=true;
      expand();
    }
    return group;
  }
  function display(name) {
    current=name;
    for (const tab of tabs.children) tab.setAttribute("aria-pressed",tab.textContent===name);
    preview.hidden=name==="Output";
    preview.replaceChildren();
    if (preview.hidden) return;
    const r=responses[select.selectedIndex];
    if (name==="Headers") pairs(r.headers,"No response headers exposed by the browser.");
    if (name==="Cookies") pairs(r.cookies,"No cookies visible to Python. Browsers hide Set-Cookie from scripts.");
    if (name==="Request") {
      preview.append(text("b",r.method+" "+r.url));
      pairs(r.sent,"No request headers set by Niquests.");
      if (r.payload) preview.append(text("pre",r.payload));
    }
    if (name==="Body") {
      if (r.body===null) preview.append(text("p","Stream not buffered. The inspector leaves it untouched."));
      else if (!r.body) preview.append(text("p","Empty response body."));
      else {
        const raw = text("pre",r.body);
        try {
          const parsed = tree(null,JSON.parse(r.body));
          const toggle = text("button","View raw text");
          toggle.onclick = () => {
            if (parsed.isConnected) { parsed.replaceWith(raw); toggle.textContent="View JSON"; }
            else { raw.replaceWith(parsed); toggle.textContent="View raw text"; }
          };
          preview.append(toggle,parsed);
        } catch { preview.append(raw); }
      }
    }
    preview.scrollTop=0;
  }
  for (const label of ["Output","Body","Headers","Cookies","Request"]) {
    const button=text("button",label);
    button.onclick=()=>display(label);
    tabs.append(button);
  }
  select.onchange=()=>{
    const r=responses[select.selectedIndex];
    const stamp=meta.querySelector("span");
    stamp.textContent=r.elapsed+" ms";
    stamp.title="Time until the response was established";
    meta.querySelector("b").textContent=r.status;
    select.title=r.url;
    select.disabled=responses.length===1;
    meta.dataset.status=String(r.status)[0];
    display(current);
  };
  return items => {
    responses=items || [];
    meta.hidden=!responses.length;
    for (const tab of tabs.children) tab.disabled=meta.hidden && tab!==tabs.firstChild;
    select.replaceChildren();
    for (const r of responses) select.add(new Option(r.method+" "+r.url));
    display("Output");
    if (items===null) {
      hint.hidden=true;
      output.hidden=false;
      output.append("Response preview unavailable.\n");
    }
    if (responses.length) select.onchange();
  };
};
