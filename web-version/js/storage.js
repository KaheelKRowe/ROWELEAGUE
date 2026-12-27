/* Saved games live in the browser (IndexedDB). Each save is one record: {name, savedAt, summary, data}, where data is the
 * engine's save as base64 text. If the browser won't allow storage (some private windows), saves are kept in memory for the visit. */
const DB_NAME = "rowe-league";
const STORE = "saves";
const memory = new Map();
let dbPromise = null;

function open() {
  if (!dbPromise) {
    dbPromise = new Promise((resolve) => {
      try {
        const request = indexedDB.open(DB_NAME, 1);
        request.onupgradeneeded = () => request.result.createObjectStore(STORE, { keyPath: "name" });
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => resolve(null);
      } catch (error) {
        resolve(null);
      }
    });
  }
  return dbPromise;
}

function run(mode, action) {
  return open().then((db) => new Promise((resolve, reject) => {
    const request = action(db.transaction(STORE, mode).objectStore(STORE));
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  }));
}

export async function usingMemoryOnly() { return (await open()) === null; }

export async function list() {
  const db = await open();
  const records = db ? await run("readonly", (s) => s.getAll()) : [...memory.values()];
  return records.map(({ name, savedAt, summary }) => ({ name, savedAt, summary })).sort((a, b) => b.savedAt.localeCompare(a.savedAt));
}

export async function get(name) {
  const db = await open();
  return db ? run("readonly", (s) => s.get(name)) : memory.get(name);
}

export async function put(record) {
  const db = await open();
  if (db) await run("readwrite", (s) => s.put(record));
  else memory.set(record.name, record);
}

export async function remove(name) {
  const db = await open();
  if (db) await run("readwrite", (s) => s.delete(name));
  else memory.delete(name);
}
