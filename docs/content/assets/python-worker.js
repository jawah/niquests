// Load the runtime only after a reader requests execution. A stop discards this worker.
const indexURL = "https://cdn.jsdelivr.net/pyodide/v0.28.1/full/";
let runtime, inspectResponses;
async function inspect(result) {
  if (!inspectResponses) {
    const source = await fetch("inspect_responses.py");
    if (!source.ok) throw new Error("Cannot load response inspector");
    const globals = runtime.toPy({});
    try {
      inspectResponses = runtime.runPython(await source.text() + "\ninspect_responses", {globals});
    } finally {
      globals.destroy();
    }
  }
  return JSON.parse(inspectResponses(runtime.globals, result));
}
async function boot(version) {
  postMessage({ status: "Loading Python…" });
  importScripts(indexURL + "pyodide.js");
  const py = await loadPyodide({ indexURL });
  postMessage({ status: "Installing Niquests " + version + "…" });
  await py.loadPackage("micropip");
  const wheel = new URL(`../wheels/niquests-${version}-py3-none-any.whl`, self.location);
  py.globals.set("_wheel", wheel.href);
  await py.runPythonAsync("import micropip\nawait micropip.install(_wheel)\nimport niquests");
  return py;
}
self.onmessage = async ({ data }) => {
  try {
    runtime ??= await boot(data.version);
    postMessage({ status: "Running…" });
    let count = 0;
    function write(text) {
      // Keep runaway output out of the DOM.
      if (count < 32768) {
        postMessage({ line: text.slice(0, 32768-count) });
        count += text.length + 1;
        if (count >= 32768) postMessage({ line: "… output truncated" });
      }
    }
    runtime.setStdout({ batched: write });
    runtime.setStderr({ batched: write });
    const result = await runtime.runPythonAsync(data.code);
    if (result !== undefined) write(String(result));
    let responses;
    if (data.inspect) {
      try { responses = await inspect(result); }
      catch { responses = null; } // A preview failure must never turn a successful run into an error.
    }
    result?.destroy?.();
    postMessage({ done: true, responses });
  } catch (error) {
    const message = error.message || String(error);
    postMessage({ startup: !runtime, error: runtime ? message : "Python could not start. Check your connection and try again.\n" + message });
  }
};
