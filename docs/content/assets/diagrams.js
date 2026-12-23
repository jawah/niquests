// Each guide keeps the explanations in Markdown for search, print and offline readers.
(() => {
  const box = document.querySelector(".guide-diagram");
  if (!box) return;
  const {node, choices} = window.niquestsDocs;
  const symbols = document.querySelector("#diagram-icons").content;
  const kind = box.dataset.chart;
  const notes = [...box.querySelectorAll("li")];
  const toolbar = node("div","");
  toolbar.className = "diagram-controls";
  toolbar.setAttribute("role","group");
  toolbar.setAttribute("aria-label",box.querySelector("p").textContent);
  for (const note of notes) {
    const button = node("button",note.querySelector("strong").textContent);
    button.type = "button";
    toolbar.append(button);
  }
  const stage = node("div","");
  stage.className = "diagram-stage";
  const list = box.querySelector("ul");
  list.before(toolbar,stage);
  list.setAttribute("aria-live","polite");

  function route(steps) {
    const path = node("div","");
    path.className = "diagram-path";
    for (const [icon,title,detail] of steps) {
      const stop = node("div","");
      stop.append(symbols.querySelector(`[data-symbol="${icon}"]`).cloneNode(true),
        node("b",title), node("span",detail));
      path.append(stop);
    }
    stage.replaceChildren(path);
  }

  function pool(i) {
    const origin = i===2 ? "cdn.example" : "api.example";
    const path = ["/items","/orders","/logo.svg"][i];
    route([
      ["globe", "GET "+path, origin],
      ["layers", i===2 ? "Pool B" : "Pool A", origin],
      [i===1 ? "refresh-cw" : "cable", i===1 ? "Reuse connection" : "Open connection", i===2 ? "Connection 2" : "Connection 1"]
    ]);
  }

  function tls(i) {
    const backend = ["ssl","rtls","utls"][i];
    route([
      ["network","Session","TLS over TCP"],
      ["shield-check","TLSConfiguration",`backend="${backend}"`],
      ["lock-keyhole",toolbar.children[i].textContent, i===0 ? "Python ssl" : `niquests[${backend}]`]
    ]);
  }

  function timeline(i) {
    const timeline = node("div","");
    timeline.className = "diagram-timeline";
    function row(label,end,start,duration) {
      const lane = node("div","");
      const bar = node("span",end);
      bar.style.marginLeft = start+"%";
      bar.style.width = duration+"%";
      lane.append(bar);
      timeline.append(node("b",label),lane);
    }
    if (kind==="race") {
      timeline.append(node("span","DNS · api.example"),node("span","Time →"));
      row("AAAA · IPv6",i ? "Cancelled" : "Timeout",0,i ? 43 : 68);
      row("A · IPv4","Connected",i ? 12 : 68,31);
      stage.replaceChildren(timeline,node("small","Illustrative timing"));
      return;
    }

    const {comparison}=JSON.parse(document.querySelector("#recordings").textContent).examples.multiplexing;
    const runs=[comparison.sequential,comparison.multiplexed];
    const duration=Math.max(...runs.flatMap(run=>Object.values(run).map(([,end])=>end)));
    timeline.append(node("span","Response arrived at"),node("span","Time →"));
    for (const [path,[start,end]] of Object.entries(runs[i])) {
      row(path+" · "+end+" ms","",100*start/duration,100*(end-start)/duration);
    }
    const protocol=comparison.protocol.replace(/\.0$/,"");
    stage.replaceChildren(timeline,node("small","One run on an open "+protocol+" connection"));
  }

  function streaming(i) {
    let chunks = stage.querySelector("input")?.valueAsNumber ?? 6;
    const blocks = node("div","");
    blocks.className = "download-blocks";
    blocks.setAttribute("aria-hidden","true");
    for (let j=0;j<8;j++) blocks.append(node("span",""));
    const slider = document.createElement("input");
    slider.type = "range";
    slider.setAttribute("aria-label","Chunks received");
    slider.min = 1;
    slider.max = 8;
    slider.value = chunks;
    const total = node("output","");
    function update() {
      chunks = slider.valueAsNumber;
      [...blocks.children].forEach((block,j)=>{
        block.className = j>=chunks ? "" : i && j<chunks-1 ? "released" : "retained";
      });
      total.textContent = `${chunks*8} KiB received · ${i ? 8 : chunks*8} KiB retained`;
      slider.setAttribute("aria-valuetext",total.textContent);
    }
    slider.oninput = update;
    update();
    stage.replaceChildren(total,blocks,slider,node("small","8 KiB per block · Body bytes only, excluding internal buffers"));
  }

  const draw = {tls,pool,streaming,multiplexing:timeline,race:timeline}[kind];
  choices(toolbar,i=>{
    draw(i);
    notes.forEach((note,j)=>note.hidden = j!==i);
  },kind==="tls" || kind==="pool" ? 0 : 1);
  box.classList.add("ready");
})();
