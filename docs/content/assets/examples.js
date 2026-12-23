// Read-only CPython recordings. No interpreter or network connection is involved in playback.
(() => {
  const {node,root}=window.niquestsDocs;
  const recordings=document.getElementById("recordings");
  const glyph=path=>`<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="${path}"/></svg>`;
  const replay=glyph("M3 11a9 9 0 1 1 2 7M3 4v7h7M10 8l6 4-6 4z");
  const play=glyph("M6 4l13 8-13 8z");
  const pause=glyph("M8 5v14m8-14v14");
  const close=glyph("M6 6l12 12M6 18 18 6");
  let stopPrevious;

  function recording(data, name, block, toolbar) {
    const {lines,duration,args=[],options=[]}=data.examples[name];
    const trigger=node("button","");
    trigger.className="watch";
    trigger.innerHTML=replay+"Replay";
    trigger.title="Play a recorded native Python session";
    trigger.setAttribute("aria-expanded","false");
    toolbar.append(trigger);
    const panel=node("section","");
    panel.className="playback";
    panel.id="replay-"+name;
    trigger.setAttribute("aria-controls",panel.id);
    panel.hidden=true;
    panel.setAttribute("aria-label","Recorded terminal output");
    panel.innerHTML=`<div class="tape-heading">
        <strong>Native recording</strong><span></span>
        <button class="close-tape" title="Close recording" aria-label="Close recording">${close}</button>
      </div>
      <pre class="tape-output" tabindex="0" aria-label="Recorded output"></pre>
      <div class="tape-controls">
        <button class="toggle-tape"></button>
        <button class="restart-tape" title="Restart" aria-label="Restart recording">${replay}</button>
        <input type="range" min="0" value="0" aria-label="Recording position">
        <time></time>
        <select aria-label="Playback speed">
          <option value=".1">0.1×</option><option value=".25">0.25×</option>
          <option value=".5" selected>0.5×</option><option value="1">1×</option><option value="2">2×</option>
        </select>
      </div>`;
    const find=key=>panel.querySelector(key);
    const heading=find(".tape-heading span");
    const original=block.closest(".migration-path .tabbed-block:first-child");
    const client=original ? original.closest(".migration-path").id : "niquests";
    const label=original ? document.getElementById("pick-"+client).textContent.trim() : "Niquests";
    heading.textContent=data.python+" · "+label+" "+data.packages[client];
    heading.title=[data.recorded.slice(0,10),data.platform,...Object.entries(data.packages).map(pair=>pair.join(" "))].join(" · ");
    const output=find("pre"), slider=find("input"), speed=find("select"), toggle=find(".toggle-tape");
    slider.max=duration;
    slider.step=1;
    const clock=find("time");
    const command=["$ python",...options,name+".py",...args].join(" ");
    if (args.length) find(".tape-heading strong").textContent="Local test server";
    output.style.minHeight=(Math.min(5,lines.length+1)*1.73+2)+"em";
    const seconds=ms=>(ms/1000).toFixed(2)+"s";
    let position=0, frame, last, visible=-1;
    function draw(ms) {
      position=Math.min(ms,duration);
      slider.value=position;
      clock.textContent=seconds(position)+" / "+seconds(duration);
      slider.setAttribute("aria-valuetext",clock.textContent);
      const count=lines.filter(([stamp])=>stamp<=position).length;
      if (count!==visible) {
        visible=count;
        output.replaceChildren(node("span",command));
        for (const [,text] of lines.slice(0,count)) output.append("\n"+text);
        output.scrollTop=output.scrollHeight;
      }
    }
    function controls() {
      const done=position===duration;
      const label=frame?"Pause":done?"Replay":"Resume";
      toggle.innerHTML=(frame?pause:done?replay:play)+label;
      toggle.title=label+" recording";
    }
    function stop() {
      cancelAnimationFrame(frame);
      frame=null;
      controls();
    }
    function tick(now) {
      draw(position+Math.max(0,now-last)*Number(speed.value));
      last=now;
      if (position===duration) stop();
      else frame=requestAnimationFrame(tick);
    }
    function start(ms) {
      stopPrevious?.();
      stopPrevious=stop;
      panel.hidden=false;
      trigger.setAttribute("aria-expanded","true");
      draw(ms);
      last=performance.now();
      frame=requestAnimationFrame(tick);
      controls();
    }
    trigger.onclick=()=>{
      start(0);
      if (panel.getBoundingClientRect().bottom>innerHeight) {
        panel.scrollIntoView({block:"nearest",behavior:"instant"});
      }
    };
    toggle.onclick=()=>frame?stop():start(position===duration?0:position);
    slider.oninput=()=>{stop(); draw(slider.valueAsNumber); controls();};
    find(".restart-tape").onclick=()=>start(0);
    find(".close-tape").onclick=()=>{
      stop();
      panel.hidden=true;
      trigger.setAttribute("aria-expanded","false");
      trigger.focus({preventScroll:true});
    };
    panel.onkeydown=event=>{if(event.key==="Escape") find(".close-tape").click();};
    // On the landing page the code and transcript live together in the right column.
    if (block.matches(".sample")) block.append(panel);
    else block.after(panel);
  }
  if (recordings) {
    const data=JSON.parse(recordings.textContent);
    for (const name of Object.keys(data.examples)) {
      const sample=document.querySelector(`.sample[data-recording="${name}"]`);
      const box=document.querySelector(".highlight.record-"+name);
      if (sample) recording(data,name,sample,sample.querySelector(".sample-head"));
      if (box) recording(data,name,box,box.previousElementSibling);
    }
  }
  const chart=document.querySelector(".speed-chart");
  if (chart) {
    const motion=matchMedia("(prefers-reduced-motion: reduce)");
    const replay=chart.querySelector(".speed-replay");
    const rows=[...chart.querySelectorAll(".speed-line")].map(line=>({
      duration:Number(line.dataset.duration),
      track:line.querySelector(".speed-track"),
      percent:line.querySelector(".speed-percent")
    }));
    let frame, restore;
    function reset() {
      cancelAnimationFrame(frame);
      clearTimeout(restore);
      chart.classList.remove("simulating","finished");
      replay.hidden=motion.matches;
    }
    function start() {
      reveal.disconnect();
      reset();
      if (motion.matches) return;
      chart.classList.add("simulating");
      // Only the average finish times were recorded. Interpolate each batch at a steady rate.
      const startTime=performance.now();
      function update(now) {
        const elapsed=Math.max(0,now-startTime);
        for (const {duration,track,percent} of rows) {
          const progress=Math.min(1,elapsed/duration);
          track.style.setProperty("--progress",progress);
          percent.textContent=progress===1 ? "✓ 100%" : Math.floor(progress*100)+"%";
        }
        if (rows.some(row=>elapsed<row.duration)) frame=requestAnimationFrame(update);
        else restore=setTimeout(()=>{
          // Crossfade the finished simulation into the recorded throughput bars.
          chart.classList.add("finished");
          restore=setTimeout(reset,280);
        },1000);
      }
      update(startTime);
    }
    const reveal=new IntersectionObserver(([entry])=>{
      if (entry.intersectionRatio>=.65) start();
    },{threshold:.65});
    reset();
    replay.onclick=start;
    motion.addEventListener("change",reset);
    reveal.observe(chart);
  }
  const tabs=[...document.querySelectorAll('.topic-tabs [role="tab"]')];
  if (tabs.length) {
    const race=document.querySelector(".race");
    const again=race.querySelector(".race-again");
    again.hidden=false;
    function showTimings() {
      if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
      for (const track of race.querySelectorAll(".track")) {
        const start=Number(track.style.getPropertyValue("--start"));
        const end=Number(track.style.getPropertyValue("--end"));
        const bar=track.querySelector("i");
        bar.getAnimations().forEach(animation=>animation.cancel());
        bar.animate({transform:["scaleX(0)","scaleX(1)"]},{duration:end-start,delay:start,fill:"backwards"});
      }
    }
    again.onclick=showTimings;
    const reveal=new IntersectionObserver(([entry])=>{
      if (entry.intersectionRatio>=.7 && !race.closest("[hidden]")) {
        reveal.disconnect();
        showTimings();
      }
    },{threshold:.7});
    const pair=document.querySelector(".pair-switch");
    pair.hidden=false;
    pair.onclick=()=>{
      const both=pair.getAttribute("aria-checked")==="false";
      stopPrevious?.();
      pair.setAttribute("aria-checked",both);
      document.querySelector(".sample[data-recording=backends]").hidden=both;
      document.querySelector(".sample[data-recording=engines]").hidden=!both;
    };
    const panels=tabs.map(tab=>document.getElementById(tab.getAttribute("aria-controls")));
    function selectTopic(tab, updateLink=false) {
      if (updateLink) history.replaceState(history.state,"",tab.hash);
      stopPrevious?.();
      tabs.forEach((item,index)=>{
        const selected=tab===item;
        item.setAttribute("aria-selected",selected);
        item.tabIndex=selected ? 0 : -1;
        panels[index].hidden=!selected;
      });
      if (tab===tabs[0]) reveal.observe(race);
      else reveal.unobserve(race);
    }
    tabs.forEach((tab,index)=>{
      tab.onclick=event=>{
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        if (tab.getAttribute("aria-selected")!=="true") selectTopic(tab,true);
      };
      tab.onkeydown=event=>{
        const next={ArrowLeft:index-1, ArrowRight:index+1, Home:0, End:tabs.length-1, " ":index}[event.key];
        if (next===undefined) return;
        event.preventDefault();
        const target=tabs[(next+tabs.length)%tabs.length];
        selectTopic(target,true);
        target.focus({preventScroll:true});
      };
    });
    const current=()=>location.hash==="#topics" ? tabs[0] : tabs.find(tab=>tab.hash===location.hash);
    selectTopic(current() || tabs[0]);
    window.addEventListener("hashchange",()=>{
      const tab=current();
      if (tab) selectTopic(tab);
    });
  }

  // Attach help to specific Python expressions without changing the copied source.
  const concepts=[
    [/\bmultiplexed\s*=\s*True\b/,"Lazy responses","Send each request now and wait for its response later. This lets you start a second request before the first finishes. HTTP/2 and HTTP/3 negotiation is automatic.","guide/multiplexing/"],
    [/\basyncio\.gather(?=\()/,"Run coroutines together","Start the async calls together and collect their results in the order you passed them in.","guide/async/"],
    [/\b(?:s|session)\.gather(?=\()/,"Wait for pending responses","With no arguments, gather() waits for every pending response on this session. Pass individual responses to wait for just those.","guide/multiplexing/#resolve-all-responses"],
    [/\blazy(?=\b)/,"Still waiting?","True means the response is pending. With AsyncSession, await session.gather(response) before reading its status. A synchronous session can wait on access.","guide/multiplexing/"],
    [/\bresolver(?=\s*=\s*resolvers\b)/,"Route DNS by hostname","The hosts parameter selects names for one resolver. Names without a matching rule use the unrestricted resolver in the same session.","guide/dns/#route-lookups-by-hostname"],
    [/\bresolver(?=\s*=)/,"Choose a DNS resolver","This session uses the selected resolver to turn hostnames into network addresses. The doh prefix sends DNS queries over HTTPS.","guide/dns/"],
    [/\b(?:backend\s*=\s*["'](?:rtls|utls|ssl)["']|tls_configuration(?=\s*=))/,"Choose a TLS backend","Select the TLS implementation for this session. The ssl, rtls and utls options use Python’s SSL module, Rustls and BoringSSL respectively.","guide/backends/"],
    [/\bdisable_http3\s*=\s*True\b/,"Disable HTTP/3","Skip QUIC for this session. HTTPS uses TLS over TCP with the remaining HTTP versions.","guide/http3/"],
    [/\bquic_cache_layer\.add_domain\b/,"Try HTTP/3 immediately","Tell this session that the host supports QUIC. The first request can try HTTP/3 without waiting for an advertisement.","guide/http3/#specify-http3-capable-endpoint-preemptively"],
    [/\bconn_info\b/,"Inspect the connection","See the negotiated protocol, TLS details and transport timings for this response. The browser hides most of this information.","guide/timings/#inspect-network-timings"],
    [/\b(?:stream\s*=\s*True|iter_content(?=\())/,"Read the body in chunks","With streaming enabled, you can start reading before downloading the whole body. Close the response when you finish.","guide/streaming/"],
    [/\biter_lines(?=\()/,"Read one line at a time","Use this when a server sends a sequence of text records. A line may span several network reads.","guide/streaming/"],
    [/\bextension\b/,"Use the upgraded connection","After a successful WebSocket handshake, use this object to exchange messages over the open connection.","guide/websockets/"],
    [/\b(?:send_payload|next_payload)(?=\()/,"Exchange messages","send_payload() writes a WebSocket message. next_payload() waits for the next message from the other end.","guide/websockets/"],
    [/\braise_for_status(?=\()/,"Check for HTTP errors","Raise an HTTPError on a 4xx or 5xx response before trying to use its contents.","guide/errors/"],
    [/\btimeout(?=\s*=)/,"Limit how long you wait","A pair sets separate connect and read timeouts in seconds. The read limit applies between reads.","guide/errors/#timeouts"],
    [/\bparams(?=\s*=)/,"Set query parameters","Niquests encodes these values into the URL. The server sees them as query parameters.","user/quickstart/#passing-parameters-in-urls"],
    [/\bjson(?=\s*=)/,"Send a JSON body","Niquests serializes the Python value and supplies the JSON content type unless you set it yourself.","guide/bodies/"],
    [/\bfiles(?=\s*=)/,"Upload files","Send form fields and file contents in a multipart request. Open local files in binary mode.","guide/uploads/"]
  ];
  const note=node("aside","");
  note.className="code-note";
  note.id="code-note";
  note.hidden=true;
  const title=node("strong",""), explanation=node("p",""), link=node("a","Read the guide →");
  explanation.id="code-explanation";
  note.append(title,explanation,link);
  document.body.append(note);
  let owner,timer;
  function hide() {
    clearTimeout(timer);
    if (!owner) return;
    owner.setAttribute("aria-expanded","false");
    owner.removeAttribute("aria-describedby");
    note.hidden=true;
    owner=null;
  }
  function leave() {
    clearTimeout(timer);
    timer=setTimeout(()=>{
      if (!note.matches(":hover,:focus-within") && !owner?.matches(":hover,:focus")) hide();
    },180);
  }
  function show(button,[,name,body,guide]) {
    clearTimeout(timer);
    if (owner===button) return;
    hide();
    owner=button;
    button.setAttribute("aria-expanded","true");
    button.setAttribute("aria-describedby",explanation.id);
    title.textContent=name;
    explanation.textContent=body;
    link.href=new URL(guide,root);
    note.hidden=false;
    note.style.left="0";
    const box=button.getBoundingClientRect();
    const left=Math.max(12,Math.min(box.left,Math.min(document.documentElement.clientWidth,document.body.clientWidth)-note.offsetWidth-14));
    const above=box.top-note.offsetHeight-7;
    const top=box.bottom+note.offsetHeight+12>innerHeight && above>0 ? above : box.bottom+7;
    note.style.left=left+"px";
    note.style.top=Math.max(8,Math.min(innerHeight-note.offsetHeight-8,top))+"px";
  }
  note.onmouseenter=()=>clearTimeout(timer);
  note.onmouseleave=note.onfocusout=leave;
  note.onkeydown=event=>{
    if (event.key==="Tab" && owner) {
      const button=owner;
      button.focus({preventScroll:true});
      if (event.shiftKey) event.preventDefault();
      else hide();
    }
  };
  document.addEventListener("keydown",event=>{
    if (event.key==="Escape" && owner) {
      if (note.contains(document.activeElement)) owner.focus({preventScroll:true});
      hide();
    }
  });
  document.addEventListener("pointerdown",event=>{
    if (owner && !owner.contains(event.target) && !note.contains(event.target)) hide();
  });
  addEventListener("scroll",event=>{if (!note.contains(event.target)) hide();},true);
  addEventListener("resize",hide);

  for (const code of document.querySelectorAll(".sample[data-recording] > pre,.code-stack .language-python:not([hidden]) pre code")) {
    if (code.closest(".migration-path .tabbed-block:first-child")) continue;
    const source=code.textContent;
    const found=[];
    for (let concept of concepts) {
      const match=concept[0].exec(source);
      if (!match) continue;
      // One example can use both protocols. Look at the URL preceding this call.
      if (match[0]==="extension" || match[0]==="next_payload") {
        const urls=source.slice(0,match.index).match(/\b(?:p?sse|wss?)(?:\+\w+)?:\/\//g);
        const scheme=urls?.at(-1);
        if (!scheme) continue;
        if (scheme.includes("sse")) {
          if (match[0]==="extension") continue;
          concept=[concept[0],"Read a server-sent event","Read one event at a time. Multiple data lines belong to the same event. None means the stream has ended.","guide/sse/"];
        }
      }
      const start=match.index, end=start+match[0].length;
      if (found.some(span=>start<span.end && end>span.start)) continue;
      found.push({start,end,concept});
      if (found.length===3) break;
    }
    if (!found.length) continue;
    const walker=document.createTreeWalker(code,NodeFilter.SHOW_TEXT);
    const parts=[];
    let offset=0;
    for (let text=walker.nextNode();text;text=walker.nextNode()) {
      parts.push({text,offset});
      offset+=text.length;
    }
    // Work backwards so splitting a token leaves earlier offsets valid.
    for (const {start,end,concept} of found.sort((a,b)=>b.start-a.start)) {
      const first=parts.findLast(p=>p.offset<=start);
      const last=parts.findLast(p=>p.offset<end);
      if (first.text.parentElement.closest(".tok-0,.tok-1,.c1,.s1,.s2,.sd,.c,.cm,a")) continue;
      const range=document.createRange();
      range.setStart(first.text,start-first.offset);
      range.setEnd(last.text,end-last.offset);
      const button=node("button","");
      button.className="code-term";
      button.type="button";
      button.setAttribute("aria-controls",note.id);
      button.setAttribute("aria-expanded","false");
      button.append(range.extractContents());
      range.insertNode(button);
      button.onmouseenter=button.onfocus=button.onclick=()=>show(button,concept);
      button.onmouseleave=button.onblur=leave;
      button.onkeydown=event=>{
        if (event.key==="Tab" && !event.shiftKey && owner===button) {
          event.preventDefault();
          link.focus({preventScroll:true});
        }
      };
    }
  }
})();
