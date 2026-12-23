(() => {
  const {workbench:box, choices} = window.niquestsDocs;
  const select = name => box.querySelector('[name="'+name+'"]');
  const feature = select("feature"), python = select("python");
  const services = select("services"), special = select("special");
  const command = document.querySelector(".test-preview pre code");
  const note = box.querySelector("[role=status]");
  const local = ["hooks","iter_lines","structures","rate_limiters","wsgi","asgi"];
  const requirements = {
    revocation:"Python 3.12 and Docker Compose. Runs fixture checks and both clients against a fresh local PKI.",
    test_cohabitation:"Python 3.11 and Docker Compose. Runs the suite twice, adding upstream urllib3 and Requests for the second run.",
    test_transport:"Python 3.11. Runs focused checks with the minimum transport and the uTLS backend.",
    wasi:"Python 3.13 and Wasmtime. CI uses Linux. Builds and runs the HTTP and socket components.",
    docs:"Python 3.12. Builds the site and checks examples, links, metadata and downloads.",
    lint:"Runs pre-commit across tracked files. Review any automatic edits before committing."
  };
  let mode;
  function render() {
    const focused = mode === 0;
    const optional = focused && local.includes(feature.value);
    feature.parentElement.hidden = !focused;
    python.parentElement.hidden = mode === 2;
    services.parentElement.hidden = !optional;
    special.parentElement.hidden = mode !== 2;
    if (mode === 2) {
      const session = special.value;
      const browser = session.startsWith("emscripten");
      command.textContent = "nox -s " + (browser ? '"'+session+'"' : session);
      note.textContent = browser
        ? "Python 3.13, the selected runtime and Docker Compose. Rebuilds dist/ and runs the Pyodide tests."
        : requirements[session];
      return;
    }
    let line = "nox -s test-"+python.value;
    if (focused) line += " -- tests/test_"+feature.value+".py";
    if (optional && services.value === "shell") line = "TRAEFIK_HTTPBIN_ENABLE=false "+line;
    if (optional && services.value === "windows") line = 'cmd.exe /d /c "set TRAEFIK_HTTPBIN_ENABLE=false&& '+line+'"';
    command.textContent = line;
    if (optional) {
      note.textContent = services.value === "auto"
        ? "This module can run without Docker. Choose your shell to skip the local protocol stack."
        : "Skips the Docker stack for this command only. Local pytest fixtures still run.";
    } else if (focused && feature.value === "unixsocket") {
      note.textContent = "Use a system with Unix sockets. Four additional cases on Linux require Docker at /var/run/docker.sock.";
    } else {
      note.textContent = focused
        ? "Start Docker for the local protocol cases. Nox manages Compose. Check the pytest summary for skips."
        : "Runs the native suite on one interpreter. Start Docker and allow network access for live cases.";
    }
  }
  // Accept known targets from the source map. The command only uses values from the selects.
  const target = new URLSearchParams(location.search).get("target");
  if ([...feature.options].some(option => option.value === target)) feature.value = target;
  if (target === "emscripten") special.value = "emscripten(node)";
  if (target === "wasi_async_components") special.value = "wasi";
  choices(box.querySelector(".choices"), i => {
    mode = i;
    render();
  }, special.value === "revocation" ? 0 : 2);
  box.addEventListener("change",render);
})();
