(() => {
  const {workbench:box,choices,root}=window.niquestsDocs;
  const routes=[
    [["HTTP adapter","Select a connection pool for this origin and apply the session’s transport settings.","api/adapters"],["urllib3-future","Resolve the address and negotiate the HTTP protocol. Several streams may share one connection.","guide/http3"]],
    [["Pyodide adapter","Translate the prepared request into a browser operation inside the Python worker.","guide/pyodide"],["Browser","Fetch handles HTTP. The browser applies CORS and chooses DNS, TLS and connection reuse.","guide/pyodide"]],
    [["App adapter","Translate the prepared request into a WSGI environment or an ASGI HTTP scope.","guide/testing"],["Application","Run the Python app in process and collect status, headers and body messages.","guide/testing"]],
    [["WASI adapter","Convert headers and body data into resources defined by the component’s WIT world.","guide/wasi"],["WASI host","The host provides the HTTP service and decides which connections the component can use.","guide/wasi"]]
  ];
  const path=box.querySelector(".architecture");
  const steps=[["Session","Merge per-request arguments with session defaults, including headers and cookies.","user/advanced"],
    ["Request","Prepare the URL, headers and request body and apply authentication.","api/models"],null,null,
    ["Response","Expose status and headers. Dispatch response hooks, apply redirect policy and let the caller read the body.","guide/responses"]];
  let index=2;
  choices(box.querySelector(".choices"),mode=>{
    steps.splice(2,2,...routes[mode]);
    [...path.children].forEach((el,i)=>el.querySelector("span").textContent=steps[i][0]);
    choices(path,i=>{
      index=i;
      const [title,body,guide]=steps[i];
      box.querySelector("strong").textContent=title;
      box.querySelector("p").textContent=body;
      const link=box.querySelector("a");
      link.textContent="Read more →";
      link.href=new URL(guide+"/",root);
    },index);
  });
})();

(() => {
  const map = document.querySelector(".code-map");
  map.prepend(document.getElementById("source-filter").content);
  const input = map.querySelector("input");
  const reset = map.querySelector("button");
  const count = map.querySelector("[role=status]");
  const rows = [...map.querySelectorAll("li")];
  function filter() {
    const query = input.value.toLowerCase().trim();
    const matching = rows.filter(row => {
      row.hidden = !row.textContent.toLowerCase().includes(query);
      return !row.hidden;
    });
    reset.disabled = !input.value;
    count.textContent = matching.length ? matching.length+" of "+rows.length+" features" : "No match. Try a module name or reset the filter.";
  }
  input.oninput = filter;
  reset.onclick = () => {
    input.value = "";
    filter();
    input.focus();
  };
  filter();
})();

// Illustrate admission to a fixed pool. Request durations are synthetic.
// Split completion from dispatch so the free slots are visible between steps.
(() => {
  const panel=document.getElementById("scheduling");
  panel.append(document.getElementById("scheduler-template").content);
  const get=selector=>panel.querySelector(selector);
  const lanes=get(".lanes"), counts=panel.querySelectorAll(".schedule-counts strong");
  const play=get("[data-play]"), step=get("[data-step]");
  const slow=get("[name=slow]"), total=100;
  let pool, next, time, timer, fill;
  function pause() {
    clearTimeout(timer);
    timer=null;
    play.querySelector("span").textContent=step.disabled ? "Replay" : "Play";
    play.classList.remove("playing");
  }
  function dispatch() {
    // Skip full connections and keep every active request on its original stream.
    for (const lane of pool) {
      for (const slot of lane.slots) {
        if (slot.id || next>total) continue;
        slot.id=next++;
        slot.start=time;
        slot.end=time+(2+slot.id%3)*(lane.slow ? 3 : 1);
      }
    }
    fill=false;
  }
  function render() {
    let active=0, done=0;
    for (const lane of pool) {
      let used=0;
      lane.slots.forEach((slot,i)=>{
        const cell=lane.cells.children[i];
        if (slot.id) used++;
        cell.textContent=slot.id ? "#"+slot.id : "Free";
        cell.className=!slot.id ? "free" : slot.start===time ? "new" : "";
        cell.style.setProperty("--elapsed",slot.id ? (time-slot.start)/(slot.end-slot.start) : 0);
      });
      const full=used===lane.slots.length;
      lane.status.textContent=(full ? "Full" : (lane.slots.length-used)+" free")+" · "+lane.done+" done";
      active+=used;
      done+=lane.done;
    }
    const waiting=total+1-next;
    [waiting,active,done].forEach((value,i)=>counts[i].textContent=value);
    step.disabled=done===total;
    get(".schedule-note").textContent=step.disabled ? "All 100 requests finished. Change the pool size or protocol to compare." :
      fill ? "Slots are free. The next step assigns waiting requests to them." :
      waiting ? "All slots are busy. Request #"+next+" waits for the next available slot." :
      "The queue is empty. The remaining requests can finish on their own connections.";
    if (step.disabled) pause();
  }
  function advance() {
    if (fill) dispatch();
    else {
      time=Math.min(...pool.flatMap(lane=>lane.slots.filter(s=>s.id).map(s=>s.end)));
      for (const lane of pool) {
        for (const slot of lane.slots) {
          if (slot.id && slot.end===time) {
            slot.id=0;
            lane.done++;
          }
        }
      }
      fill=next<=total;
    }
    render();
  }
  function reset() {
    const limit=Number(get("[name=limit]").value);
    const connections=Number(get("[name=connections]").value);
    next=1;
    time=0;
    lanes.replaceChildren();
    pool=Array.from({length:connections},(_,i)=>{
      const row=document.createElement("div");
      const title=document.createElement("strong"),status=document.createElement("span");
      const cells=document.createElement("div");
      const delayed=slow.checked && !i;
      title.textContent="Connection "+(i+1)+(delayed ? " · Slow" : "");
      cells.className="streams";
      const slots=Array.from({length:limit},()=>{
        cells.append(document.createElement("span"));
        return {};
      });
      row.append(title,status,cells);
      lanes.append(row);
      return {slots,cells,status,slow:delayed,done:0};
    });
    dispatch();
    render();
    pause();
  }
  function tick() {
    advance();
    if (!step.disabled) timer=setTimeout(tick,fill ? 450 : 760);
  }
  panel.onchange=reset;
  get("[data-reset]").onclick=reset;
  step.onclick=()=>{ pause(); advance(); };
  play.onclick=()=>{
    if (timer) return pause();
    if (step.disabled) reset();
    play.querySelector("span").textContent="Pause";
    play.classList.add("playing");
    tick();
  };
  document.addEventListener("visibilitychange",()=>{ if (document.hidden) pause(); });
  reset();
})();
