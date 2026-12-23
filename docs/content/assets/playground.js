(() => {
  const {copy, download, track} = window.niquestsDocs;
  const version = document.querySelector('meta[name="niquests-version"]').content;
  const workerURL = new URL("python-worker.js",document.currentScript.src);
  const playground = new URL("../playground/",workerURL);
  const icons = {
    expand:'<path d="M9 4H4v5m11-5h5v5M4 15v5h5m6 0h5v-5"/>',
    shrink:'<path d="M4 9h5V4m6 0v5h5M9 20v-5H4m16 0h-5v5"/>',
    sync:'<path d="M3 7h17l-4-4M21 17H4l4 4"/>',
    async:'<path d="M3 12h4c5 0 4-6 9-6h5m-3-3 3 3-3 3M7 12c5 0 4 6 9 6h5m-3-3 3 3-3 3"/>',
    fetch:'<path d="M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5"/>',
    send:'<path d="m3 3 19 9-19 9 3-9-3-9Zm3 9h16"/>',
    concurrent:'<path d="M3 5h17l-3-3m3 3-3 3M3 12h11m-3-3 3 3-3 3M3 19h17l-3-3m3 3-3 3"/>',
    play:'<path d="m6 4 13 8-13 8z" fill="currentColor"/>',
    reset:'<path d="M3 11a9 9 0 1 1 2 7M3 4v7h7"/>',
    copy:'<rect x="8" y="8" width="13" height="13" rx="2"/><path d="M15 5V3H4Q3 3 3 4V15H5"/>',
    save:'<path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/>',
    terminal:'<path d="m4 5 7 7-7 7m9-1h7"/>',
    open:'<path d="M10 5H4v15h15v-6M13 4h7v7m0-7L10 14"/>',
    stop:'<rect x="5" y="5" height="14" width="14" fill="currentColor"/>'
  };
  const icon = key => `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${icons[key]}</svg>`;
  function request(sync, method, args) {
    return sync ? `niquests.${method}(${args})` : `asyncio.run(niquests.a${method}(${args}))`;
  }
  const examples = {
    fetch: {
      label:"Fetch data", method:"GET",
      hint:'Change "world" and run it again to see what the server received.',
      code:sync=>`${sync ? "" : "import asyncio\n"}import niquests

url = "https://httpbingo.org/get"
params = {"hello": "world"}
response = ${request(sync,"get","url, params=params")}

# Show the query the server received.
print(response.status_code)
print(response.json()["args"])`
    },
    send: {
      label:"Send JSON", method:"POST",
      hint:'Edit the name in the JSON body, then check what the server sends back.',
      code:sync=>`${sync ? "" : "import asyncio\n"}import niquests

url = "https://httpbingo.org/post"
payload = {"name": "Niquests"}
response = ${request(sync,"post","url, json=payload")}
response.raise_for_status()

# The server echoes the JSON we sent.
print(response.json()["json"])`
    },
    concurrent: {
      label:"Asyncio", method:"GET",
      hint:"Use asyncio to run two requests together. Each response has its own URL and status code.",
      code:()=>`import asyncio
import niquests

async def main():
    async with niquests.AsyncSession() as session:
        return await asyncio.gather(
            session.get("https://httpbingo.org/get"),
            session.get("https://httpbingo.org/uuid"),
        )

responses = asyncio.run(main())
for response in responses:
    print(response.url, response.status_code)`
    }
  };
  // Tokenize for display only. All code and runtime output are plain text nodes.
  function highlight(pre, text) {
    const tokens = /(#.*)|("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')|\b(import|as|from|await|async|with|for|in|if|else|def|try|except|return|True|False|None)\b|\b(\d+)\b|(\b[a-zA-Z_]\w*)(?=\()/g;
    let pos = 0;
    const frag = document.createDocumentFragment();
    for (const match of text.matchAll(tokens)) {
      frag.append(text.slice(pos,match.index));
      const part = document.createElement("span");
      part.className = "tok-"+match.slice(1).findIndex(Boolean);
      part.textContent = match[0];
      frag.append(part);
      pos = match.index+match[0].length;
    }
    frag.append(text.slice(pos)+"\n");
    pre.replaceChildren(frag);
  }
  document.querySelectorAll(".sample[data-recording] pre").forEach(code => highlight(code,code.textContent));
  // Only the greeting is editable through Send. Arbitrary Python stays in the editor.
  function connectEcho(box, source, editor, run) {
    const field=box.querySelector("input"), send=box.querySelector("button");
    const reply=box.querySelector("output"), placeholder=reply.textContent;
    const greeting=/^message = (".*")$/m;
    const script=value=>source.replace(greeting,()=>"message = "+JSON.stringify(value));
    function sync() {
      const match=editor.value.match(greeting);
      let value;
      try { if (match) value=JSON.parse(match[1]); } catch {}
      const custom=typeof value!=="string" || script(value)!==editor.value;
      send.disabled=field.disabled=custom;
      if (!custom) field.value=value;
      reply.classList.remove("received");
      reply.textContent=custom ? "Use Run for edited Python. Reset to use Send again." : placeholder;
    }
    field.oninput=()=>{
      editor.value=script(field.value);
      editor.dispatchEvent(new Event("input"));
    };
    box.querySelector("form").onsubmit=event=>{
      event.preventDefault();
      if (!active && script(field.value)===editor.value) run.click();
    };
    box.hidden=false;
    return {
      sync,
      start() {
        if (field.disabled) return;
        send.disabled=field.disabled=true;
        reply.classList.remove("received");
        reply.textContent="Waiting for the server…";
      },
      finish(status, text) {
        sync();
        if (field.disabled) return;
        reply.classList.toggle("received",status==="Finished");
        reply.textContent=status==="Finished" ? text : "No reply. Check the Python output.";
      }
    };
  }
  let worker, active;
  function mount(el, code, filename) {
    const presets=Boolean(el.dataset.playground);
    const full=el.dataset.playground==="full";
    let initial, current, draft;
    if (full && location.hash==="#editor") {
      try {
        draft=sessionStorage.getItem("niquests-example");
        sessionStorage.removeItem("niquests-example");
      } catch {}
    }
    const rows = presets ? Math.max(...Object.values(examples).map(e=>e.code(false).split("\n").length)) : Math.max(4,code.split("\n").length);
    el.classList.add("lab");
    el.innerHTML = `<div class="lab-top">
      <strong>${icon("terminal")} ${full ? "Python" : "Try it live"}</strong>
      ${presets ? `<small class="lab-method"></small>
      <div class="lab-choices">
        <div class="lab-tabs" role="group" aria-label="Example"></div>
        <div class="lab-modes" role="group" aria-label="Python interface">
          <button value="sync">${icon("sync")}Sync</button><button value="async">${icon("async")}Async</button>
        </div>
      </div>` : ""}
      <div class="lab-tools">
        <button data-tool="reset" title="Reset code" aria-label="Reset code">${icon("reset")}</button>
        <button data-tool="save" title="Download Python" aria-label="Download Python">${icon("save")}</button>
        <button data-tool="copy" title="Copy code" aria-label="Copy code">${icon("copy")}</button>
        <button class="run" title="Run code (Ctrl or Cmd + Enter)">${icon("play")} Run</button>
      </div></div>
      <div class="editor"><div class="numbers" aria-hidden="true"></div>
        <pre class="syntax" aria-hidden="true"></pre>
        <textarea wrap="off" autocomplete="off" autocapitalize="off" spellcheck="false" aria-label="Edit Python code"></textarea>
      </div>
      <div class="hint"><strong>Output</strong><p></p></div>
      <pre class="output" aria-label="Program output" aria-live="polite" hidden></pre>
      <div class="lab-bottom"><span role="status">Ready</span><span>Python · Pyodide · Niquests ${version}</span></div>
      `;
    if (full) {
      el.insertAdjacentHTML("beforeend", `<form class="prompt" hidden>
        <span aria-hidden="true">&gt;&gt;&gt;</span>
        <input aria-label="Python expression" placeholder="Inspect a variable or enter Python" spellcheck="false" autocomplete="off" autocapitalize="off">
        <button type="submit">Enter</button>
      </form>`);
    }
    const find = sel => el.querySelector(sel);
    const input=find("textarea"), pre=find(".syntax"), lines=find(".numbers");
    const prompt = find(".prompt"), hint = find(".hint");
    const run=find(".run"), output=find(".output"), status=find("[role=status]");
    const inspect = full && window.createInspector?.(el,output,hint);
    const box=el.closest(".topic.websockets")?.querySelector(".echo");
    const echo=box && connectEcho(box,code,input,run);
    if (full) {
      // Move the existing editor into a modal so the worker, draft and history survive.
      const screen=document.createElement("dialog");
      screen.className="full-editor";
      screen.setAttribute("aria-label","Fullscreen playground");
      el.after(screen);
      const button=document.createElement("button");
      button.dataset.tool="fullscreen";
      find(".lab-tools").prepend(button);
      function label(expanded) {
        button.title=expanded?"Exit fullscreen (Esc)":"Enter fullscreen";
        button.setAttribute("aria-label",button.title);
        button.innerHTML=icon(expanded?"shrink":"expand");
      }
      label(false);
      button.onclick=()=>{
        if (screen.open) return screen.close();
        screen.append(el);
        screen.showModal();
        label(true);
        input.focus({preventScroll:true});
      };
      screen.onclose=()=>{
        screen.before(el);
        label(false);
        button.focus({preventScroll:true});
      };
    } else {
      const open=document.createElement("button");
      open.dataset.tool="open";
      open.title="Open in playground";
      open.setAttribute("aria-label",open.title);
      open.innerHTML=icon("open");
      open.onclick=()=>{
        try {
          sessionStorage.setItem("niquests-example",input.value);
          location.assign(playground.href+"#editor");
        } catch { status.textContent="Enable session storage to open your code"; }
      };
      find(".lab-tools").prepend(open);
    }
    function update() {
      const count = input.value.split("\n").length;
      lines.textContent=Array.from({length:count}, (_,i)=>i+1).join("\n");
      highlight(pre,input.value);
      if (active!==el) echo?.sync();
      input.style.height=(Math.min(18,Math.max(rows,count))+1)*1.75+"em";
    }
    input.oninput=update;
    input.onscroll=()=>{
      pre.scrollTop=lines.scrollTop=input.scrollTop;
      pre.scrollLeft=input.scrollLeft;
    };
    function reset(code, value=code) {
      initial=code;
      input.value=value;
      if (inspect) inspect([]);
      input.scrollLeft=input.scrollTop=0;
      output.hidden=true; output.textContent="";
      if (prompt) prompt.hidden = !worker;
      hint.hidden=false;
      hint.querySelector("p").textContent=examples[current]?.hint || "Run the example to see what it prints.";
      status.textContent="Ready";
      update();
    }
    if (presets) {
      const tabs=find(".lab-tabs"), modes=find(".lab-modes");
      const edits=new Map();
      const supportsSync=typeof WebAssembly.Suspending==="function";
      const query=new URLSearchParams(location.search);
      const key=query.get("example")?.toLowerCase();
      let preferred=(key==="sync" || query.get("mode")==="sync") && supportsSync?"sync":"async";
      let selected;
      function choose(task) {
        if (active) return;
        if (selected) edits.set(selected,input.value);
        current=task;
        const example=examples[task];
        const mode=task==="concurrent"?"async":preferred;
        selected=task+"-"+mode;
        for (const button of tabs.children) button.setAttribute("aria-pressed",button.value===task);
        modes.hidden=!example;
        for (const button of modes.children) {
          button.setAttribute("aria-pressed",button.value===mode);
          const reason=button.value!=="sync" ? "" : !supportsSync ? "Sync calls require a browser with JSPI support." :
            task==="concurrent" ? "This example uses asyncio.gather() and requires Async." : "";
          button.disabled=Boolean(reason);
          button.title=reason;
        }
        const badge=find(".lab-method");
        badge.textContent=example?.method || "";
        badge.hidden=!example;
        badge.dataset.type=task;
        const source=example ? example.code(mode==="sync") : draft;
        reset(source,edits.get(selected));
      }
      for (const task of [...(draft ? ["draft"] : []),...Object.keys(examples)]) {
        const button=document.createElement("button");
        button.value=task;
        if (task==="concurrent") button.setAttribute("aria-label","Asyncio requests");
        button.innerHTML=icon(task==="draft"?"terminal":task)+"<span>"+(examples[task]?.label || "Your code")+"</span>";
        button.onclick=()=>choose(task);
        if (task==="concurrent") button.querySelector("span").insertAdjacentHTML("beforeend","<span> requests</span>");
        tabs.append(button);
      }
      for (const button of modes.children) button.onclick=()=>{preferred=button.value;choose(current);};
      choose(draft?"draft":key==="post" || key==="send"?"send":key==="concurrent"?"concurrent":"fetch");
    } else reset(code);
    find('[data-tool="reset"]').onclick=()=>reset(initial);
    find('[data-tool="copy"]').onclick=e=>copy(input.value,e.currentTarget);
    find('[data-tool="save"]').onclick=()=>save(input.value,filename);
    function finish(message, terminate=false) {
      find(".lab-modes")?.removeAttribute("inert");
      if (terminate) { worker.terminate(); worker=null; }
      active=null;
      if (output.hidden) {
        hint.hidden=false;
        hint.querySelector("p").textContent=terminate ? "Run again to restart Python." : "Finished without output. Use print() to display a value.";
      }
      if (prompt) {
        prompt.hidden = !worker;
        prompt.querySelector("input").disabled=false;
        if (output.textContent.includes(">>> ")) prompt.querySelector("input").focus({preventScroll:true});
      }
      status.textContent=message;
      echo?.finish(message,output.textContent.replace(/\n$/, ""));
      run.innerHTML=icon("play")+" Run";
      el.removeAttribute("aria-busy");
      document.querySelectorAll(".lab .run, .lab-tabs button, [data-tool=reset]").forEach(b=>b.disabled=false);
    }
    function execute(code, append=false) {
      if(active) return;
      if (inspect) {
        if (append) find(".inspect-tabs button").click();
        else inspect([]);
      }
      hint.hidden=append;
      hint.querySelector("p").textContent="Waiting for output…";
      output.hidden=!append;
      if (append) output.append(">>> " + code + "\n");
      else output.textContent="";
      if (prompt) prompt.querySelector("input").disabled=true;
      worker ??= new Worker(workerURL);
      active=el;
      echo?.start();
      find(".lab-modes")?.setAttribute("inert","");
      el.setAttribute("aria-busy","true");
      document.querySelectorAll(".lab .run, .lab-tabs button, [data-tool=reset]").forEach(b=>b.disabled=b!==run);
      run.innerHTML=icon("stop")+" Stop";
      status.textContent="Starting…";
      track("example_run",{example:el.dataset.playground || "guide"});
      worker.onerror=({message})=>{hint.hidden=true;output.hidden=false;output.textContent=message;finish("Worker error",true);};
      worker.onmessage=({data})=>{
        if(data.status) status.textContent=data.status;
        if(data.line!==undefined || data.error) {
          hint.hidden=true;
          output.hidden=false;
          output.append((data.error ?? data.line)+"\n");
          output.scrollTop=output.scrollHeight;
        }
        if(data.error) finish("Error",data.startup);
        if(data.done) {
          if (inspect && (!append || data.responses?.length)) inspect(data.responses);
          finish("Finished");
        }
      };
      worker.postMessage({code,version,inspect:Boolean(inspect)});
    }
    if (prompt) {
      const field=prompt.querySelector("input");
      const history=[];
      let position=0;
      prompt.onsubmit=e=>{
        e.preventDefault();
        if (active || !field.value.trim()) return;
        history.push(field.value);
        position=history.length;
        execute(field.value,true);
        field.value="";
      };
      field.onkeydown=e=>{
        if (e.key!=="ArrowUp" && e.key!=="ArrowDown") return;
        e.preventDefault();
        position=Math.min(history.length,Math.max(0,position+(e.key==="ArrowUp"?-1:1)));
        field.value=history[position] || "";
      };
    }
    run.onclick=()=>{
      if(active===el) finish("Stopped",true);
      else execute(input.value);
    };
    input.onkeydown=e=>{
      if((e.metaKey||e.ctrlKey)&&e.key==="Enter"&&!active) {e.preventDefault();run.click();}
    };
  }
  function save(code, filename="niquests-example.py") {
    const source = /\bawait\b|async (with|for)/.test(code) && !/asyncio\.run\(/.test(code)
      ? "import asyncio\n\nasync def main():\n"+code.split("\n").map(line=>line?"    "+line:"").join("\n")+"\n\nasyncio.run(main())" : code;
    download(filename,source.trimEnd()+"\n");
  }
  Object.assign(window.niquestsDocs, {highlight, save});
  // Keep Zensical's linked radio controls and each editor's state.
  document.querySelectorAll("article .tabbed-set").forEach(set=>{
    const labels = [...set.querySelectorAll(":scope > .tabbed-labels > label")];
    if (labels.map(label=>label.textContent.trim()).join("|") !== "Sync|Async") return;
    if (set.querySelectorAll(":scope > .tabbed-content > .tabbed-block > .language-python:only-child").length !== 2) return;
    set.classList.add("code-stack");
    labels.forEach(label=>{
      const link = label.querySelector("a") || label;
      link.insertAdjacentHTML("afterbegin", icon(label.textContent.trim().toLowerCase()));
    });
  });
  for (const sample of document.querySelectorAll(".sample[data-live]")) {
    const code=sample.querySelector("pre").textContent;
    const editor=document.createElement("div");
    sample.replaceChildren(editor);
    mount(editor,code);
  }
  document.querySelectorAll("[data-playground]").forEach(el=>mount(el));
  const recipe = document.querySelector('link[type="text/markdown"]')?.href.match(/\/markdown\/cookbook\/([\w-]+)\.md$/)?.[1];
  document.querySelectorAll("article .highlight").forEach(box=>{
    const code=box.querySelector("code");
    if (!code || !box.matches(".language-python, .play") || (!box.classList.contains("play") && /\/(api|community\/updates)\//.test(location.pathname))) return;
    const text=code.textContent.trimEnd();
    if(box.classList.contains("first-run")) {
      const first=document.createElement("div");
      mount(first, text);
      box.hidden=true;
      box.after(first);
      return;
    }
    const paired = box.closest(".code-stack");
    if (!paired) {
      const wrapper = document.createElement("div");
      wrapper.className = "code-stack single-example";
      box.before(wrapper);
      wrapper.append(box);
    }
    const recording=[...box.classList].find(name=>name.startsWith("record-"))?.slice(7);
    const alternate = paired && box.closest(".tabbed-block").matches(":last-child");
    const filename = recipe ? recipe+(alternate ? "_async" : "")+".py" : recording ? recording+".py" : undefined;
    const actions=document.createElement("div");
    actions.className="snippet-actions";
    actions.innerHTML=`
      <button data-tool="save" title="Download Python" aria-label="Download Python">${icon("save")}</button>
      <button data-tool="copy" title="Copy code" aria-label="Copy code">${icon("copy")}</button>`;
    if (!paired) {
      const label=document.createElement("strong");
      label.innerHTML=icon("terminal");
      label.append(filename || (box.classList.contains("snippet") ? "Snippet" :
        box.classList.contains("local-setup") ? "Local setup" : "Python"));
      actions.prepend(label);
    }
    const saveButton=actions.querySelector('[data-tool="save"]');
    if (box.classList.contains("snippet")) saveButton.remove();
    // Recorded scripts are complete, even when an app callback contains await.
    else if (recording) saveButton.onclick=()=>download(filename,text+"\n");
    else saveButton.onclick=()=>save(text,filename);
    actions.querySelector('[data-tool="copy"]').onclick=e=>copy(text,e.currentTarget);
    box.before(actions);
    if(box.classList.contains("play")){
      const open=document.createElement("button");
      open.className="try";
      open.setAttribute("aria-label","Try in browser");
      open.innerHTML=icon("play")+"<span>Try<span> in browser</span></span>";
      open.onclick=()=>{
        const editor=document.createElement("div");
        mount(editor, text, filename);
        actions.replaceWith(editor);
        box.hidden=true;
        editor.querySelector("textarea").focus({preventScroll:true});
      };
      actions.append(open);
    }
  });
})();
