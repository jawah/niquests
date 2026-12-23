(() => {
  const {workbench:box,node,root}=window.niquestsDocs;
  const table=document.querySelector("article table");
  const targets=["user/install","user/install","guide/pyodide","guide/wasi","guide/wasi"];
  const notes={
    "Native":"Use the standard Niquests client on this interpreter.",
    "JSPI":"Synchronous browser calls require JavaScript Promise Integration. Use async calls if it is unavailable.",
    "Fetch":"The browser’s Fetch API controls the network request and applies cross-origin rules.",
    "Preview 2":"Build a synchronous component with Preview 2 socket interfaces and grant network access.",
    "Preview 3":"Use the Preview 3 async socket world and a compatible host.",
    "HTTP 0.2":"Import the synchronous WASI HTTP interfaces and grant outbound HTTP.",
    "HTTP 0.3":"Use an async WASI HTTP component and matching host support.",
    "Browser":"The browser chooses this setting. Niquests cannot override it.",
    "Host":"Your WASI HTTP service owns this capability. Check its configuration.",
    "Negotiated":"The connection and peer must agree on HTTP/2. Protocol fallback is possible.",
    "qh3":"Install niquests[http3] if qh3 is missing. The server must support QUIC and the network must allow UDP.",
    "Check build":"Check the component’s available packages and transport capabilities before relying on this feature.",
    "Check backend":"Python’s SSL implementation and the available optional TLS wheels determine the choices.",
    "WS extra":"Install niquests[ws] or a supported alternative WebSocket backend.",
    "Configurable":"Set this on a native session. Optional backends may require extra packages.",
    "Host grant":"The component needs the host’s network and name lookup capabilities.",
    "Rustls":"Include the Rustls backend and grant socket access for HTTPS.",
    "Browser API":"Niquests uses the browser WebSocket implementation. Origin restrictions still apply.",
    "Unavailable":"This transport does not expose this capability to Niquests.",
    "Transport":"Only measurements exposed by the selected transport are available.",
    "Sockets":"Use the matching sync or async socket world and grant network access.",
    "WIT streams":"Requires a version of WIT HTTP exposing the relevant body resources."
  };
  const names=[...table.querySelectorAll("th")].map(el=>el.textContent);
  const detail=node("div","");
  detail.className="step-info";
  detail.setAttribute("aria-live","polite");
  box.append(detail);
  for (const row of table.tBodies[0].rows) {
    const feature=row.cells[0].textContent;
    for (const cell of [...row.cells].slice(1)) {
      const label=cell.textContent.trim();
      const button=node("button",label);
      const title=names[cell.cellIndex]+" · "+feature;
      button.setAttribute("aria-label",title+" · "+label);
      button.setAttribute("aria-pressed","false");
      button.onclick=()=>{
        table.querySelector('[aria-pressed=true]')?.setAttribute("aria-pressed","false");
        button.setAttribute("aria-pressed","true");
        const link=node("a","Setup guide →");
        link.href=new URL(targets[cell.cellIndex-1]+"/",root);
        const note=label==="Check build" && feature==="HTTP/3"
          ? "Confirm that qh3 can run on this target and the host allows UDP. Building qh3 from source may require a compiler."
          : notes[label];
        detail.replaceChildren(node("strong",title),node("p",note),link);
        if (box.getBoundingClientRect().top<0) box.scrollIntoView({block:"center"});
      };
      (cell.querySelector("div") || cell).replaceChildren(button);
    }
  }
  table.classList.add("runtime-table");
  table.querySelector("button").click();
})();
