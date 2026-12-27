/* Runs the Python game engine (Pyodide) off the page's main thread, so a long simulation never freezes the screen.
 *
 * Messages in:  {id, type: "init", pyodideUrl, version}  and  {id, type: "call", name, args}
 * Messages out: {id, ok, result | error}  and, while starting up, {type: "progress", text}
 */
// A module worker, because Pyodide ships as an ES module.
let callApi = null;

function post(message) { self.postMessage(message); }
function progress(text) { post({ type: "progress", text }); }

async function fetchText(url, version) {
  const response = await fetch(`${url}?v=${encodeURIComponent(version)}`);
  if (!response.ok) throw new Error(`Couldn't load ${url} (${response.status})`);
  return response.text();
}

async function init({ pyodideUrl, version }) {
  progress("Loading Python (the first visit downloads about 10 MB, then it is cached)...");
  const { loadPyodide } = await import(pyodideUrl + "pyodide.mjs");
  const pyodide = await loadPyodide({ indexURL: pyodideUrl });

  progress("Loading the game files...");
  const engineUrl = new URL("../engine/", self.location.href);
  const gameUrl = new URL("../../terminal-version/", self.location.href);
  const modules = JSON.parse(await fetchText(new URL("modules.json", engineUrl), version));
  pyodide.FS.mkdir("/game");
  const files = await Promise.all([
    ...modules.map(async (name) => [name, await fetchText(new URL(name, gameUrl), version)]),
    fetchText(new URL("RLweb.py", engineUrl), version).then((text) => ["RLweb.py", text]),
  ]);
  for (const [name, text] of files) pyodide.FS.writeFile(`/game/${name}`, text);

  progress("Starting the game engine...");
  pyodide.runPython('import sys\nsys.path.insert(0, "/game")\nimport RLweb');
  callApi = pyodide.runPython("RLweb.call");
}

self.onmessage = async (event) => {
  const { id, type } = event.data;
  try {
    if (type === "init") {
      await init(event.data);
      post({ id, ok: true });
    } else if (type === "call") {
      if (!callApi) throw new Error("The game engine isn't loaded yet.");
      const text = callApi(event.data.name, JSON.stringify(event.data.args || []));
      post({ id, ok: true, result: JSON.parse(text) });
    }
  } catch (error) {
    post({ id, ok: false, error: String(error && error.message ? error.message : error) });
  }
};
