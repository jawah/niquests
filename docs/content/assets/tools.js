// Generate local Python examples without opening a connection.
(() => {
  const template = document.getElementById("tool");
  const tool = document.getElementById("interactive");
  tool.append(template.content);
  const {copy, download, highlight} = window.niquestsDocs;
  const get = selector => tool.querySelector(selector);
  const input = name => get(`[name="${name}"]`);
  const code = get(".generated code");
  get("[data-copy-code]").onclick = e => copy(code.textContent.trimEnd(), e.currentTarget);
  get("[data-save]").onclick = () => download(template.dataset.name+".py", code.textContent);
  function choose(button) {
    for (const other of button.parentElement.children) other.setAttribute("aria-pressed",button===other);
  }
  function call(name, params) {
    const single=name+"("+params.join(", ")+")";
    if (params.length<=1 && !single.includes("\n") && single.length<54) return single;
    return name+"(\n"+params.join(",\n").replace(/^/gm,"    ")+",\n)";
  }
  function tlsSettings(backend, resolver) {
    const version=input("version").value;
    const trust=input("trust").value;
    const verify=trust!=="none";
    const strategy=input("strategy").value;
    const checkRevocation=verify && strategy!=="none";
    const strict=input("strict"), ech=input("ech");
    input("strategy").disabled=!verify;
    strict.disabled=!checkRevocation;
    if (strict.disabled) strict.checked=false;
    const warning=get(".tls-warning");
    warning.hidden=checkRevocation;
    if (!checkRevocation) {
      warning.querySelector("span").textContent=!verify
        ? "Use only for local testing. Niquests skips certificate, hostname and revocation checks."
        : "Niquests may accept revoked certificates. Certificate chain and hostname checks remain enabled.";
    }
    const supportsECH=backend==="rtls" || backend==="utls";
    const compatibleDNS=!resolver || resolver.startsWith("doh+");
    ech.disabled=!supportsECH || version==="2" || !compatibleDNS;
    if (ech.disabled) ech.checked=false;
    get("#strict-hint").textContent=!verify ? "Enable certificate validation to check revocation."
      : strict.disabled ? "Enable revocation checks to use strict mode."
      : "Reject unknown OCSP status and warn on failed checks.";
    get("#ech-hint").textContent=!supportsECH ? "Choose Rustls or BoringSSL TLS backend." :
      version==="2" ? "Set TLS version to Backend default to enable ECH."
      : !compatibleDNS ? "Choose an HTTPS resolver or Session default for this example."
      : resolver ? "Use the selected HTTPS resolver to look up ECH settings."
      : "Use Cloudflare DNS over HTTPS to look up ECH settings.";

    const options=[], policy=[], args=[], notes=[];
    const blocks=["import niquests"];
    if (backend!=="auto") options.push(`backend="${backend}"`);
    if (version) {
      blocks[0]+="\nfrom niquests.packages.urllib3.contrib.anytls import ssl";
      for (const field of ["min_version","max_version"]) options.push(`${field}=ssl.TLSVersion.TLSv1_${version}`);
    }
    if (options.length) {
      blocks.push("tls = "+call("niquests.TLSConfiguration",options));
      args.push("tls_configuration=tls");
    }
    if (trust==="custom") {
      args.push('verify="/path/to/ca.pem"');
      notes.push("Replace /path/to/ca.pem with your CA bundle.");
    }
    if (!verify) {
      args.push("verify=False");
      notes.push("Certificate validation is off. Use this script only for local testing.");
    } else if (strategy==="none") {
      args.push("revocation_configuration=None");
      notes.push("Revocation checks are off.");
    } else {
      if (strategy) policy.push("strategy=niquests.RevocationStrategy."+strategy);
      if (strict.checked) policy.push("strict_mode=True");
      if (policy.length) {
        blocks.push("revocation = "+call("niquests.RevocationConfiguration",policy));
        args.push("revocation_configuration=revocation");
      }
    }
    if (ech.checked) {
      if (!resolver) args.push('resolver="doh+cloudflare://"');
      notes.push("The example stops at the first response so you can check ECH before any redirect.");
    }
    return {blocks,args,notes,ech};
  }
  function session(mode) {
    const disabledVersions = group => {
      const fields=[...get(group).querySelectorAll("input")];
      if (!fields.some(f=>f.checked)) fields.forEach(f=>f.checked=true);
      const selected=fields.filter(f=>f.checked);
      for (const f of fields) f.disabled=f.checked && selected.length===1;
      return fields.filter(f=>!f.checked).map(f=>"disable_"+f.name+"=True");
    };
    const versions=disabledVersions(".version-set");
    const families=disabledVersions(".family-row");
    const tls12=input("version").value==="2";
    const h1Only=input("http1").checked && !input("http2").checked && (!input("http3").checked || tls12);
    const h3Only=!input("http1").checked && !input("http2").checked;
    const multiplex=input("multiplexed");
    multiplex.disabled=h1Only;
    if (h1Only) multiplex.checked=false;
    get("#multiplex-hint").textContent=h1Only ? "Enable HTTP/2 or HTTP/3 to use lazy responses." :
      "Submit two requests before waiting for their responses.";
    const resolver=input("resolver").value;
    const custom=resolver==="custom";
    get("[data-custom]").hidden=!custom;
    const race=input("happy_eyeballs").value;
    get("[data-race]").hidden=input("addresses").disabled=race!=="custom";
    const keepalive=input("keepalive").checked;
    get("#ping-hint").textContent=keepalive ? "The pool checks connection age before reuse. "+
      (h1Only ? "HTTP/1.1 has no PING frames." : "HTTP/2 and HTTP/3 can ping idle connections.")
      : "The connection age limit and idle pings are off.";
    function showLimits(section, enabled) {
      section.hidden=!enabled;
      for (const field of section.querySelectorAll("input")) field.disabled=!enabled;
    }
    showLimits(get(".time-limits:not([data-timeouts])"),keepalive);
    const idleWindow=input("keepalive_idle_window");
    idleWindow.closest("label").hidden=h1Only;
    idleWindow.disabled=!keepalive || h1Only;
    showLimits(get("[data-timeouts]"),!!input("timeout").value);
    const {blocks,args,notes,ech}=tlsSettings(input("backend").value,resolver);
    const urls=get("#resolver-urls").value.trim().split(/\n/).map(line=>line.trim()).filter(Boolean);
    const invalid=get('input[type=number]:invalid');
    let error="";
    if (invalid) {
      const kind=invalid.step==="any" ? "a number" : "a whole number";
      const label=invalid.labels[0].firstChild.textContent.trim().toLowerCase();
      error=invalid.validity.rangeOverflow ? "Choose a smaller value for "+label+"." :
        `Enter ${kind} of at least ${invalid.min} for ${label}.`;
    } else if (h3Only && tls12) {
      error="HTTP/3 requires TLS 1.3. Allow TLS 1.3 or enable another HTTP version.";
    } else if (custom && (!urls.length || urls.some(url=>!validResolver(url)))) {
      error="Enter a resolver URL on each line, for example doh+google:// or dot://dns.google.";
    }
    const message=get(".config-error");
    message.hidden=!error;
    message.textContent=error;
    share.disabled=!!error || custom;
    for (const action of tool.querySelectorAll("[data-copy-code],[data-save]")) action.disabled=!!error;
    for (const section of settings) {
      section.classList.toggle("changed",[...section.querySelectorAll("[name]")].some(modified));
    }
    get("[data-reset]").disabled=mode==="sync" && !custom && !error && ![...controls].some(modified) && !urls.length;
    if (error) {
      get(".explanation span").textContent="Complete the settings to generate a Python script.";
      return "";
    }

    if (resolver==="split" || (custom && urls.length>1)) {
      const list=custom ? urls : ["system://default?hosts=example.org,*.example.org","doh+google://"];
      args.push("resolver=[\n"+list.map(url=>"    "+JSON.stringify(url)+",").join("\n")+"\n]");
      if (!custom) notes.push("The system resolves example.org and its direct subdomains. Other lookups use Google over HTTPS.");
    } else if (resolver) {
      args.push("resolver="+JSON.stringify(custom ? urls[0] : resolver));
    }
    function number(name) {
      const field=input(name);
      if (modified(field)) args.push(name+"="+field.valueAsNumber);
    }
    number("retries");
    if (input("timeout").value) {
      args.push("timeout=("+input("connect").valueAsNumber+", "+input("read").valueAsNumber+")");
    }
    if (tls12 && input("http3").checked) notes.push("TLS 1.2 rules out HTTP/3.");
    if (multiplex.checked) args.push("multiplexed=True");
    args.push(...versions,...families);
    number("pool_connections");
    number("pool_maxsize");
    if (race) args.push("happy_eyeballs="+(race==="auto" ? "True" : input("addresses").valueAsNumber));
    if (!keepalive) {
      args.push("keepalive_delay=None","keepalive_idle_window=None");
    } else {
      number("keepalive_delay");
    }
    if (!idleWindow.disabled) {
      number("keepalive_idle_window");
      if (idleWindow.valueAsNumber<30) notes.push("Pinging after less than 30 seconds of inactivity can cause excessive traffic.");
      if (idleWindow.valueAsNumber>input("keepalive_delay").valueAsNumber) notes.push("The connection expires before the first ping.");
    }
    if (h3Only) notes.push("HTTP/3 requires QUIC support and UDP access. This session cannot fall back to TCP.");
    if (multiplex.checked) notes.push("gather() resolves pending responses. HTTP/1.1 responses are already available.");
    if (race) notes.push("Happy Eyeballs can race multiple addresses, even within a single IP version.");
    if (!input("ipv4").checked) notes.push("The host and your network must support IPv6.");
    if (input("backend").value!=="auto" && input("http3").checked && !tls12) {
      notes.push("HTTP/3 uses qh3. Your TLS backend selection applies to connections over TCP.");
    }
    if (!notes.length) notes.push(versions.length ? "Niquests can negotiate only the selected HTTP versions." :
      "Niquests negotiates the HTTP version automatically. The script prints the version used for this request.");
    get(".explanation span").textContent=notes.join(" ");

    const isAsync=mode==="async";
    const wait=isAsync ? "await " : "";
    const client=call(isAsync ? "niquests.AsyncSession" : "niquests.Session",args);
    const lines=[(isAsync ? "async " : "")+"with "+client+" as session:"];
    if (input("trust").value==="none") lines.unshift("# Local testing only. The server's identity is not verified.");
    const origin=ech.checked ? "https://encryptedsni.com" : "https://www.cloudflare.com";
    const path=ech.checked ? "/" : "/robots.txt";
    const redirects=ech.checked ? ", allow_redirects=False" : "";
    if (multiplex.checked) {
      lines.push('    base = "'+origin+'"',
        `    first = ${wait}session.get(base + "${path}"${redirects})`,
        `    second = ${wait}session.get(base + "/favicon.ico"${redirects})`,
        "    "+wait+"session.gather()",
        "    for r in (first, second):");
    } else {
      lines.push('    url = "'+origin+path+'"',
        "    r = "+wait+"session.get(url"+redirects+")");
    }
    const indent=multiplex.checked ? "        " : "    ";
    lines.push(indent+"info = r.conn_info",
      indent+"print(r.status_code, info.http_version.value)",
      indent+"print(info.tls_version.name)");
    if (ech.checked) lines.push(indent+'print("ECH accepted", info.tls_ech_accepted)');
    const body=lines.join("\n");
    if (isAsync) blocks[0]="import asyncio\n"+blocks[0];
    const setup=blocks.join("\n\n");
    return isAsync ? setup+"\n\n\nasync def main():\n"+body.replace(/^/gm,"    ")+"\n\n\nasyncio.run(main())" :
      setup+"\n\n"+body;
  }
  function validResolver(url) {
    // Custom input stays local. A provider shortcut may omit the hostname.
    if (/[\s@\\'"\x00-\x1f]/.test(url)) return false;
    try {
      const parsed=new URL(url);
      return /^(system|doh|dot|doq|dou):$/.test(parsed.protocol) && !!parsed.hostname ||
        /^(doh|dot|doq|dou)\+[a-z0-9-]+:\/\//.test(url);
    } catch { return false; }
  }
  function modified(field) {
    if (field.type==="checkbox") return field.checked!==field.defaultChecked;
    if (field.type==="number") return field.valueAsNumber!==Number(field.defaultValue);
    return field.selectedIndex!==0;
  }
  function lifecycle(mode) {
    const quic=mode==="quic", reused=mode==="reuse";
    const stages=get(".stages");
    const buttons=stages.querySelectorAll("button");
    buttons[1].querySelector("span").textContent=quic?"QUIC":"TCP";
    buttons.forEach((b,i)=>b.disabled=reused && i<3);
    const selected=stages.querySelector('[aria-pressed="true"]');
    if (!selected || selected.disabled) choose(buttons[reused?3:0]);
    const step=Number(stages.querySelector('[aria-pressed="true"]').value);
    const [title,description,guide,expression]=[
      ["Resolve the hostname","The resolver looks up the server address. The time can include a cache lookup or a network query.","dns","r.conn_info.resolution_latency"],
      [quic?"Establish QUIC":"Establish TCP",quic?"QUIC builds a connection over UDP with an integrated TLS handshake.":"The client establishes a TCP connection to the server before starting TLS.","http3","r.conn_info.established_latency"],
      ["Authenticate the server",quic?"TLS 1.3 runs inside QUIC. The separate handshake timing may be unavailable.":"TLS verifies the peer and negotiates a protocol for the secure connection.","backends","r.conn_info.tls_handshake_latency, repr(r.conn_info.tls_version)"],
      ["Send the request",reused?"The second request can use an existing connection if the server keeps it open.":"Niquests sends the prepared headers and body over the negotiated HTTP version.","hooks","r.conn_info.request_sent_latency, r.conn_info.http_version"],
      ["Receive the response","Inspect status and elapsed time as soon as the response arrives. With streaming enabled the body can be read in chunks.","streaming","r.status_code, r.elapsed"]
    ][step];
    get(".stage-description strong").textContent=title;
    get(".stage-description p").textContent=description;
    get(".stage-description a").href="../../guide/"+guide+"/";
    return `import niquests

url = "https://www.cloudflare.com/robots.txt"
with niquests.Session(${quic?"":"disable_http3=True"}) as s:
${quic?'    s.quic_cache_layer.add_domain("www.cloudflare.com")\n':reused?"    s.get(url)  # Warm up the pool\n":""}    with s.get(url, stream=True) as r:
        print(${expression})
        for chunk in r.iter_content(8192):
            print(len(chunk))`;
  }
  const settings=[...tool.querySelectorAll(".builder-section")];
  const generate={session,lifecycle}[template.dataset.name];
  const share=get("[data-share]");
  const controls=tool.querySelectorAll("[name]");
  if (share) {
    const url=new URL(location.href);
    const mode=url.searchParams.get("mode");
    const selected=[...tool.querySelectorAll(".choices button")].find(el=>el.value===mode);
    if (selected) choose(selected);
    const initial=get(".choices button");
    const sectionName=url.searchParams.get("section");
    const initialSection=settings.find(section=>section.dataset.section===sectionName) || settings[0];
    for (const field of controls) {
      if (field.type==="number") field.max=Number.MAX_SAFE_INTEGER;
      const value=url.searchParams.get(field.name);
      if (value===null) continue;
      if (field.type==="checkbox") field.checked=value==="1";
      else if (field.type==="number") {
        field.value=value;
        if (!field.validity.valid) field.value=field.defaultValue;
      } else if (field.options && [...field.options].some(o=>o.value===value)) field.value=value;
    }
    for (const section of settings) {
      section.open=section===initialSection || [...section.querySelectorAll("[name]")].some(modified);
    }
    get("[data-reset]").onclick=()=>{
      choose(initial);
      for (const section of settings) section.open=section===initialSection;
      get("#resolver-urls").value="";
      for (const field of controls) {
        if (field.type==="checkbox") field.checked=field.defaultChecked;
        else if (field.type==="number") field.value=field.defaultValue;
        else field.selectedIndex=0;
      }
      update();
    };
    share.onclick=()=>{
      const link=new URL(location.pathname,location.origin);
      if (initialSection!==settings[0] && initialSection.open) link.searchParams.set("section",initialSection.dataset.section);
      link.searchParams.set("mode",get('.choices [aria-pressed=true]').value);
      for (const field of controls) {
        if (modified(field)) link.searchParams.set(field.name,field.type==="checkbox"?Number(field.checked):field.value);
      }
      copy(link.href,share);
    };
  }
  function update() {
    highlight(code,generate(get('.choices [aria-pressed="true"]').value));
  }
  for (const button of tool.querySelectorAll(".choices button,.stages button")) {
    button.onclick=()=>{
      choose(button);
      update();
    };
  }
  tool.oninput=update;
  update();
})();
