// Parse only a bounded subset of a command line. No shell, network or file access.
(() => {
  const {workbench: box, highlight, copy, save, choices} = window.niquestsDocs;
  const get = selector => box.querySelector(selector);
  const input = get("textarea"), output=get("pre code"), status=get("[role=status]");
  const checked = name => get(`[name="${name}"]`).checked;
  const quote = JSON.stringify;
  const secret = /(?:token|secret|auth|key|session|signature|cookie|passw|credential|csrf|bearer)/i;

  function tokens(text) {
    const words=[];
    let word="", delimiter="", started=false;
    for (let i=0;i<text.length;i++) {
      const c=text[i];
      if (c==="\\" && delimiter!=="'") {
        const next=text[++i];
        if (!next) throw Error("Finish the escaped character.");
        if (next==="\n") continue;
        if (delimiter && !['"', "\\", "$", "`"].includes(next)) word+="\\";
        word+=next;
      } else if (c===delimiter) delimiter="";
      else if (!delimiter && (c==="'" || c==='"')) delimiter=c;
      else if (!delimiter && /\s/.test(c)) {
        if (started) words.push(word);
        started=false; word="";
        if (c==="\n") throw Error("Paste one command, using backslashes to continue lines.");
        continue;
      } else if ((delimiter!=="'" && (c==="$" || c==="`")) || (!delimiter && "|&;<>()".includes(c))) {
        throw Error("Use literal values and quote URLs. Shell operators are unsupported.");
      } else word+=c;
      started=true;
    }
    if (delimiter) throw Error("Close the quoted string.");
    if (started) words.push(word);
    if (words.shift()!=="curl") throw Error("Start with curl and an HTTP or HTTPS URL.");
    return words;
  }
  function convert(text, asyncMode) {
    const args=tokens(text.trim().replaceAll("\r\n","\n"));
    const redact=checked("redact"), stream=checked("stream"), session=checked("session");
    const headers=new Map(), fields=[], files=[], options=[], data=[];
    let method="", address="", redirects=false, user, cookie, timeout, json=false, hidden=0;
    function mask(value, sensitive=true) {
      if (!redact || !sensitive) return value;
      hidden++;
      return "REDACTED";
    }
    function header(name,value) {
      const key=name.toLowerCase();
      if (!/^[\w.-]+$/.test(name) || /[\r\n]/.test(value)) throw Error("Use a single Name: value for each header.");
      if (headers.has(key)) throw Error("Combine repeated headers before converting.");
      headers.set(key,[name,mask(value,secret.test(key))]);
    }
    const aliases={"-X":"--request","-H":"--header","-A":"--user-agent","-b":"--cookie","-u":"--user",
      "-d":"--data","-F":"--form","-m":"--max-time"};
    for (let i=0;i<args.length;i++) {
      let flag=args[i];
      if (["--location","-L"].includes(flag)) { redirects=true; continue; }
      if (["--head","-I"].includes(flag)) { method="HEAD"; continue; }
      if (["--silent","-s","--show-error","-S","-sS"].includes(flag)) continue;
      let attached;
      if (flag.startsWith("--") && flag.includes("=")) {
        const pos=flag.indexOf("=");
        attached=flag.slice(pos+1); flag=flag.slice(0,pos);
      } else if (flag.length>2 && Object.hasOwn(aliases,flag.slice(0,2))) {
        attached=flag.slice(2); flag=flag.slice(0,2);
      }
      const option=flag.startsWith("-");
      const value=option ? attached ?? args[++i] : flag;
      if (value===undefined) throw Error("This option needs a value.");
      switch (option ? aliases[flag] ?? flag : "--url") {
        case "--url":
          if (address) throw Error("Convert one URL at a time.");
          address=value; break;
        case "--request": method=value.toUpperCase(); break;
        case "--user-agent": header("User-Agent",value); break;
        case "--header": {
          const pos=value.indexOf(":");
          if (pos<1) throw Error("Use a header in Name: value format.");
          header(value.slice(0,pos).trim(),value.slice(pos+1).trim());
          break;
        }
        case "--user": {
          const split=value.indexOf(":");
          if (split<0) throw Error("Use a sample username and password separated by a colon.");
          user=`(${quote(mask(value.slice(0,split)))}, ${quote(mask(value.slice(split+1)))})`;
          break;
        }
        case "--cookie":
          if (!value.includes("=")) throw Error("Use literal cookies instead of a cookie file.");
          cookie=mask(value); break;
        case "--max-time":
          if (!Number.isFinite(+value) || +value<=0) throw Error("Enter a positive timeout in seconds.");
          timeout=+value; break;
        case "--form": {
          const pos=value.indexOf("=");
          const key=value.slice(0,pos), part=value.slice(pos+1);
          if (pos<1 || part.startsWith("<") || part.includes(";")) throw Error("Use name=value or name=@file for multipart fields.");
          if (part.startsWith("@")) {
            if (part==="@-" || part.includes(",") || part.length<2) throw Error("Choose one file per field.");
            files.push(part.slice(1));
            fields.push(`(${quote(key)}, upload_${files.length})`);
          } else fields.push(`(${quote(key)}, (None, ${quote(mask(part,secret.test(key)))}))`);
          break;
        }
        case "--json": json=true; // falls through
        case "--data": case "--data-raw":
          if (value.startsWith("@") && flag!=="--data-raw") throw Error("Use literal data or -F for a file upload.");
          data.push(value); break;
        default: throw Error("Unsupported option. Check the list below the converter.");
      }
    }
    if (!/^https?:\/\//i.test(address)) throw Error("Include a full HTTP or HTTPS URL.");
    let url;
    try { url=new URL(address); } catch { throw Error("Check the URL and port."); }
    if (url.username || url.password) throw Error("Remove credentials from the URL. Use -u with sample values instead.");
    if (redact && url.search) {
      const params=new URLSearchParams();
      for (const [k,v] of url.searchParams) params.append(k,mask(v));
      url.search=params;
    }
    url.hash="";
    if (fields.length && data.length) throw Error("Choose multipart fields or a data body.");
    if (user && headers.has("authorization")) throw Error("Choose -u or a single Authorization header.");
    if (cookie!==undefined) header("Cookie",cookie);
    if (user) options.push("auth="+user);
    if (fields.length) {
      if (headers.has("content-type")) throw Error("Remove Content-Type so Niquests can create a multipart boundary.");
      options.push(`files=[${fields.join(", ")}]`);
    }
    if (data.length) {
      const raw=data.join("&");
      if (json || headers.get("content-type")?.[1].toLowerCase().includes("json")) {
        let parsed;
        try {
          parsed=JSON.parse(raw,(key,value)=>mask(value,secret.test(key)));
        } catch { throw Error("Check the JSON body for missing quotes or commas."); }
        if (json && !headers.has("accept")) header("Accept","application/json");
        if (parsed===null) {
          options.push('data="null"');
          if (!headers.has("content-type")) header("Content-Type","application/json");
        } else options.push("json="+python(parsed));
      } else {
        const form=new URLSearchParams(raw);
        if (raw.includes("=")) {
          options.push("data="+python([...form].map(([k,v])=>[k,mask(v,secret.test(k))])));
        } else {
          options.push("data="+quote(mask(raw)));
          if (!headers.has("content-type")) header("Content-Type","application/x-www-form-urlencoded");
        }
      }
    }
    if (headers.size) options.push("headers="+python(Object.fromEntries(headers.values())));
    if (!redirects) options.push("allow_redirects=False");
    if (timeout) options.push("timeout="+timeout);
    if (stream) options.push("stream=True");
    method ||= data.length || fields.length ? "POST" : "GET";
    if (!/^[A-Z]+$/.test(method)) throw Error("Check the request method.");
    const indent=code=>code.split("\n").map(line=>"    "+line).join("\n");
    const client=session ? "s.request" : asyncMode ? "niquests.arequest" : "niquests.request";
    let code=`r = ${asyncMode?"await ":""}${client}(\n    ${quote(method)},\n    ${quote(url.href)},`;
    for (const option of options) code+="\n    "+option+",";
    code+="\n)";
    if (stream) {
      const prefix=asyncMode?"async ":"";
      code+=`\n${prefix}with r:\n    r.raise_for_status()\n    ${prefix}for chunk in ${asyncMode?"await ":""}r.iter_content(8192):\n        print(len(chunk))`;
    } else code+="\nprint(r.status_code)\nprint(r.text)";
    for (let i=files.length;i>0;i--) code=`with open(${quote(files[i-1])}, "rb") as upload_${i}:\n`+indent(code);
    if (session) code=(asyncMode?"async with niquests.AsyncSession()":"with niquests.Session()")+" as s:\n"+indent(code);
    status.textContent=(hidden?"Sensitive values replaced. ":redact?"Review before copying. ":"Redaction off. ")+"No request sent.";
    return asyncMode ? "import asyncio\nimport niquests\n\nasync def main():\n"+indent(code)+"\n\nasyncio.run(main())" : "import niquests\n\n"+code;
  }
  function python(value) {
    if (Array.isArray(value)) return "["+value.map(python).join(", ")+"]";
    if (value===null) return "None";
    if (typeof value==="object") return "{"+Object.entries(value).map(([k,v])=>quote(k)+": "+python(v)).join(", ")+"}";
    if (typeof value==="boolean") return value?"True":"False";
    if (typeof value==="number" && (!Number.isFinite(value) || (Number.isInteger(value) && !Number.isSafeInteger(value)))) throw Error("Number outside the supported JSON range.");
    return quote(value);
  }
  const download=get("[data-save]"), clipboard=get("[data-copy-code]");
  let source="", asyncMode=false;
  function show() {
    try {
      source=convert(input.value,asyncMode);
    } catch (error) {
      status.textContent=error instanceof RangeError ? "Simplify the command or JSON." : error.message;
      source="";
    }
    download.disabled=clipboard.disabled=!source;
    highlight(output,source);
  }
  get("[data-clear]").onclick=()=>{input.value=""; show(); input.focus();};
  download.onclick=()=>save(source);
  clipboard.onclick=()=>copy(source,clipboard);
  box.addEventListener("input",show);
  choices(get(".choices"),i=>{asyncMode=i===1;show();});
})();
