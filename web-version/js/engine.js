/* The page's side of the conversation with the Python engine (see worker.js and engine/RLweb.py). */
const DEFAULT_PYODIDE = "https://cdn.jsdelivr.net/npm/pyodide@314.0.8/";
const VERSION = "6";   // change to make browsers fetch the game files again

export class Engine {
  constructor(onProgress) {
    this.onProgress = onProgress || (() => {});
    this.nextId = 1;
    this.waiting = new Map();
    this.worker = new Worker("js/worker.js", { type: "module" });
    this.worker.onmessage = (event) => {
      const message = event.data;
      if (message.type === "progress") return this.onProgress(message.text);
      const pending = this.waiting.get(message.id);
      if (!pending) return;
      this.waiting.delete(message.id);
      message.ok ? pending.resolve(message) : pending.reject(new Error(message.error));
    };
    this.worker.onerror = (event) => {
      for (const pending of this.waiting.values()) pending.reject(new Error(event.message || "The game engine crashed."));
      this.waiting.clear();
    };
  }

  send(payload) {
    return new Promise((resolve, reject) => {
      const id = this.nextId++;
      this.waiting.set(id, { resolve, reject });
      this.worker.postMessage({ id, ...payload });
    });
  }

  /** Starts Python. A "?pyodide=/some/path/" in the address overrides where Pyodide is loaded from (used for testing offline). */
  init() {
    const override = new URLSearchParams(location.search).get("pyodide");
    return this.send({ type: "init", pyodideUrl: override || DEFAULT_PYODIDE, version: VERSION });
  }

  /** Runs one engine action. Resolves to {ok, data, log} or {ok: false, error}. */
  async call(name, ...args) {
    const message = await this.send({ type: "call", name, args });
    return message.result;
  }
}
