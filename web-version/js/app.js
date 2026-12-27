/* Rowe League, web version: the screens.
 *
 * The game itself runs in Python (see worker.js and engine/RLweb.py). This file only asks the engine for data and
 * draws it. Everything the engine returns is plain data; nothing here knows the game's rules.
 */
import { Engine } from "./engine.js";
import * as store from "./storage.js";

const app = document.getElementById("app");
const toastBox = document.getElementById("toast");
const AUTOSAVE = "Autosave";

let engine = null;
let screen = "loading";          // loading | start | new | game
let loadingText = "Loading Rowe League...";
let busy = "";                   // text shown over the page while the engine works
let game = null;                 // the engine's state() for the game in progress
let view = "dashboard";          // dashboard | roster | standings | schedule | saves
let simLog = [];                 // what the engine reported after the last action
let draft = null;                // the new-game setup: {data, level, step}
let cache = {};                  // data for the current view
let rosterTeam = null;           // team id shown on the roster screen (null = your team)
let sort = { key: "ovr", dir: -1 };
let saves = [];
let modal = "";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

const esc = (value) => String(value).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function money(amount) {
  if (Math.abs(amount) >= 1_000_000) return `$${(amount / 1_000_000).toFixed(1)}M`;
  return `$${Math.round(amount / 1000)}K`;
}

function toast(text) {
  toastBox.textContent = text;
  toastBox.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { toastBox.hidden = true; }, 5000);
}

function when(iso) {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

/** Asks the engine to do something. Returns {data, log} or null (after showing the problem). */
async function run(name, ...args) {
  let result;
  try {
    result = await engine.call(name, ...args);
  } catch (error) {
    toast(`The game engine stopped: ${error.message}`);
    return null;
  }
  if (!result.ok) {
    toast(result.error);
    if (result.trace) console.error(result.trace);
    return null;
  }
  return result;
}

async function working(text, task) {
  busy = text;
  render();
  try {
    return await task();
  } finally {
    busy = "";
    render(true);
  }
}

function render(keepScroll = false) {
  const y = window.scrollY;
  const body = { loading: renderLoading, start: renderStart, new: renderNewGame, game: renderGame }[screen]();
  app.innerHTML = body + modal + (busy ? `<div class="busy"><div class="spinner"></div><p>${esc(busy)}</p></div>` : "");
  window.scrollTo(0, keepScroll ? y : 0);
}

function table(columns, rows, { sortable = false, rowClass = () => "" } = {}) {
  const head = columns.map((c) => {
    const label = esc(c.label);
    const arrow = sortable && sort.key === c.key ? (sort.dir < 0 ? " ▾" : " ▴") : "";
    return sortable && c.sortable !== false
      ? `<th class="${c.num ? "num" : ""}"><button class="th" data-action="sort" data-key="${c.key}">${label}${arrow}</button></th>`
      : `<th class="${c.num ? "num" : ""}">${label}</th>`;
  }).join("");
  const body = rows.map((row) => `<tr class="${rowClass(row)}">${columns.map((c) => `<td class="${c.num ? "num" : ""}">${c.html ? c.html(row) : esc(c.value(row))}</td>`).join("")}</tr>`).join("");
  return `<div class="table-wrap"><table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
}

// ---------------------------------------------------------------------------
// Screens: loading, start, new game
// ---------------------------------------------------------------------------

function renderLoading() {
  return `<div class="center-screen"><h1 class="logo">Rowe League</h1><div class="spinner"></div><p class="muted">${esc(loadingText)}</p></div>`;
}

function savesList(withExtras = true) {
  if (!saves.length) return `<p class="muted">No saved games yet.</p>`;
  return table([
    { label: "Name", value: (s) => s.name },
    { label: "Team", value: (s) => s.summary.team || "" },
    { label: "Season", value: (s) => `${s.summary.season} · ${s.summary.phase}` },
    { label: "Record", value: (s) => s.summary.record },
    { label: "Saved", value: (s) => when(s.savedAt) },
    { label: "", html: (s) => `<div class="row-buttons"><button data-action="load-slot" data-name="${esc(s.name)}">Load</button>${withExtras ? `<button class="ghost" data-action="export-slot" data-name="${esc(s.name)}">Download</button><button class="ghost danger" data-action="delete-slot" data-name="${esc(s.name)}">Delete</button>` : ""}</div>` },
  ], saves);
}

function renderStart() {
  const auto = saves.find((s) => s.name === AUTOSAVE);
  return `<div class="start">
    <h1 class="logo">Rowe League</h1>
    <p class="tagline">Run a basketball team: the roster, the cap, the trade market, the draft and free agency.</p>
    <div class="start-buttons">
      <button class="primary big" data-action="new-game">New game</button>
      ${auto ? `<button class="big" data-action="load-slot" data-name="${AUTOSAVE}">Continue<span class="sub">${esc(auto.summary.team)} · ${esc(auto.summary.season)} · ${esc(auto.summary.record)}</span></button>` : ""}
    </div>
    <section class="card"><h2>Saved games</h2>${savesList()}
      <label class="file-button ghost">Import a save file<input type="file" accept=".rlsave,.gz,application/gzip,application/octet-stream" data-change="import-file" hidden></label>
    </section>
    <p class="muted small">Saves are kept in this browser. Use Download to keep a copy or move a game to another device.</p>
  </div>`;
}

function renderNewGame() {
  const { data, level, step } = draft;
  if (step === "difficulty") {
    const cards = Object.keys(data.difficulties).map((name) => `<button class="card choice" data-action="pick-difficulty" data-level="${name}">
        <h3>${name}</h3><p>${esc(data.difficulties[name][0].toUpperCase() + data.difficulties[name].slice(1))}.</p><p class="muted small">${data.pools[name].length} team${data.pools[name].length === 1 ? "" : "s"} to choose from</p></button>`).join("");
    return `<div class="page narrow"><button class="ghost" data-action="home">← Back</button><h1>New game</h1>
      <p>Choose a difficulty. It only decides which teams you can start with.</p><div class="choices">${cards}</div></div>`;
  }
  const allowed = new Set(data.pools[level]);
  const rows = data.teams.filter((t) => allowed.has(t.id));
  return `<div class="page"><button class="ghost" data-action="difficulty-back">← Difficulty</button><h1>Choose your team</h1>
    <p>${esc(level)}: ${esc(data.difficulties[level])}.</p>
    ${table([
      { label: "Team", value: (t) => t.name },
      { label: "Conference", value: (t) => t.conference },
      { label: "Division", value: (t) => t.division },
      { label: "Team OVR", num: true, value: (t) => t.ovr.toFixed(1) },
      { label: "", html: (t) => `<button class="primary" data-action="choose-team" data-id="${t.id}">Choose</button>` },
    ], rows)}
    <p><button class="ghost" data-action="reroll">Generate a different league</button></p></div>`;
}

// ---------------------------------------------------------------------------
// The game screen
// ---------------------------------------------------------------------------

const TABS = [["dashboard", "Dashboard"], ["roster", "Roster"], ["standings", "Standings"], ["schedule", "Schedule"], ["saves", "Saves"]];

function renderGame() {
  const tabs = TABS.map(([id, label]) => `<button class="tab ${view === id ? "active" : ""}" data-action="view" data-view="${id}">${label}</button>`).join("");
  return `<header class="topbar">
      <div><span class="team-name">${esc(game.team.name)}</span> <span class="record">${game.team.wins}-${game.team.losses}</span></div>
      <div class="meta">${esc(game.date)} · ${esc(game.phase)} · ${esc(game.difficulty)}</div>
      <button class="ghost" data-action="home">Menu</button>
    </header>
    <nav class="tabs" aria-label="Sections">${tabs}</nav>
    <main class="page">${{ dashboard: renderDashboard, roster: renderRoster, standings: renderStandings, schedule: renderSchedule, saves: renderSaves }[view]()}</main>`;
}

function gameRows(list, empty) {
  if (!list || !list.length) return `<p class="muted">${empty}</p>`;
  return table([
    { label: "Date", value: (g) => g.date },
    { label: "", value: (g) => (g.home ? "vs" : "@") },
    { label: "Opponent", value: (g) => g.opponent },
    { label: "Result", html: (g) => g.played ? `<button class="link ${g.win ? "win" : "loss"}" data-action="box" data-index="${g.index}">${g.win ? "W" : "L"} ${esc(g.score)}</button>` : "" },
  ], list);
}

function renderDashboard() {
  const banners = game.banners.map((b) => `<div class="banner">${esc(b)}</div>`).join("");
  const sim = cache.schedule || { played: [], upcoming: [] };
  const play = game.can_sim ? `<div class="sim-buttons">
        <button class="primary" data-action="sim" data-mode="game">Sim to your next game</button>
        <button data-action="sim" data-mode="week">Sim 1 week</button>
        <button data-action="sim" data-mode="month">Sim 30 days</button>
        ${game.can_sim_to_deadline ? `<button data-action="sim" data-mode="deadline">Sim to the trade deadline</button>` : ""}
        <button data-action="sim" data-mode="season">Sim the rest of the regular season</button></div>`
    : `<p>The regular season is over (${esc(game.phase)} phase). The playoffs, draft, contracts and free agency get their own screens in the next update.
        Until then this runs them for you: the playoffs are simulated, the draft is auto-picked, your players are re-signed if they are willing, your roster is filled to ${game.min_roster} and free agency runs to the end.</p>
       <button class="primary" data-action="quick-offseason">Run the offseason (temporary)</button>`;
  const champion = game.champions.length ? `<p class="muted">Last champion: ${esc(game.champions[game.champions.length - 1])}</p>` : "";
  return `${banners}
    <div class="cards">
      <div class="card stat"><span class="label">Record</span><span class="value">${game.team.wins}-${game.team.losses}</span><span class="muted small">${game.games_left} games left</span></div>
      <div class="card stat"><span class="label">${esc(game.season_label)} · ${esc(game.phase)}</span><span class="value small-value">${esc(game.date)}</span><span class="muted small">${esc(game.next)}</span></div>
      <div class="card stat"><span class="label">Payroll</span><span class="value">${money(game.payroll)}</span><span class="muted small">${esc(game.cap_text)}</span></div>
      <div class="card stat"><span class="label">Roster</span><span class="value">${game.roster_count} / ${game.max_roster}</span><span class="muted small">Team OVR ${game.team.ovr.toFixed(1)}</span></div>
    </div>
    <section class="card"><h2>${esc(game.action)}</h2>${play}${champion}</section>
    ${simLog.length ? `<section class="card" aria-live="polite"><h2>What happened</h2><ul class="log">${simLog.map((l) => `<li>${esc(l)}</li>`).join("")}</ul></section>` : ""}
    <div class="two-col">
      <section class="card"><h2>Recent results</h2>${gameRows(sim.played.slice(0, 5), "No games played yet.")}</section>
      <section class="card"><h2>Coming up</h2>${gameRows(sim.upcoming.slice(0, 5), "No games left this season.")}</section>
    </div>`;
}

function renderRoster() {
  if (!cache.roster) return `<p class="muted">Loading...</p>`;
  const { team, players } = cache.roster;
  const options = (cache.teams || []).map((t) => `<option value="${t.id}" ${t.id === team.id ? "selected" : ""}>${esc(t.name)}${t.user ? " (you)" : ""}</option>`).join("");
  const rows = [...players].sort((a, b) => {
    const x = a[sort.key], y = b[sort.key];
    return (typeof x === "string" ? x.localeCompare(y) : x - y) * sort.dir;
  });
  return `<div class="toolbar"><label>Team <select data-change="roster-team">${options}</select></label>
      <span class="muted">${esc(team.conference)} · ${esc(team.division)} · ${team.wins}-${team.losses} · Team OVR ${team.ovr.toFixed(1)} · Payroll ${money(team.payroll)} · ${esc(team.cap_text)}${team.dead_cap ? ` · Dead cap ${money(team.dead_cap)}` : ""}</span></div>
    ${table([
      { key: "name", label: "Player", value: (p) => p.name },
      { key: "position", label: "Pos", value: (p) => p.position },
      { key: "age", label: "Age", num: true, value: (p) => p.age },
      { key: "ovr", label: "OVR", num: true, value: (p) => p.ovr },
      { key: "potential", label: "Pot", value: (p) => p.potential },
      { key: "archetype", label: "Archetype", value: (p) => p.archetype },
      { key: "salary", label: "Salary", num: true, value: (p) => money(p.salary) },
      { key: "years", label: "Yrs", num: true, html: (p) => p.expired ? `<span class="tag">expired</span>` : p.years },
      { key: "minutes", label: "Min", num: true, value: (p) => Math.round(p.minutes) },
      { key: "ppg", label: "PPG", num: true, value: (p) => (p.games ? p.ppg.toFixed(1) : "-") },
      { key: "rpg", label: "RPG", num: true, value: (p) => (p.games ? p.rpg.toFixed(1) : "-") },
      { key: "apg", label: "APG", num: true, value: (p) => (p.games ? p.apg.toFixed(1) : "-") },
    ], rows, { sortable: true, rowClass: (p) => (p.expired ? "expired" : "") })}`;
}

function renderStandings() {
  if (!cache.standings) return `<p class="muted">Loading...</p>`;
  return `<div class="two-col">${cache.standings.conferences.map((c) => `<section><h2>${esc(c.conference)} Conference</h2>${c.divisions.map((d) => `<h3>${esc(d.division)}</h3>${table([
    { label: "Team", value: (t) => t.name },
    { label: "W", num: true, value: (t) => t.wins },
    { label: "L", num: true, value: (t) => t.losses },
    { label: "PCT", num: true, value: (t) => t.pct.toFixed(3) },
    { label: "DIFF", num: true, value: (t) => (t.diff > 0 ? "+" : "") + t.diff.toFixed(1) },
  ], d.teams, { rowClass: (t) => (t.user ? "you" : "") })}`).join("")}</section>`).join("")}</div>`;
}

function renderSchedule() {
  if (!cache.schedule) return `<p class="muted">Loading...</p>`;
  const s = cache.schedule;
  return `<p>Record ${s.wins}-${s.losses} · ${s.left} games left. Select a result to see its box score.</p>
    <div class="two-col"><section><h2>Recent results</h2>${gameRows(s.played, "No games played yet.")}</section>
    <section><h2>Upcoming</h2>${gameRows(s.upcoming, "No games left this season.")}</section></div>`;
}

function renderSaves() {
  const name = `${game.team.name} ${game.season_label}`;
  return `<section class="card"><h2>Save this game</h2>
      <form class="inline-form" data-submit="save-slot"><label>Name <input name="name" value="${esc(name)}" maxlength="40" required></label><button class="primary">Save</button></form>
      <p class="muted small">Saving under an existing name replaces that save.</p></section>
    <section class="card"><h2>Saved games</h2>${savesList()}
      <label class="file-button ghost">Import a save file<input type="file" accept=".rlsave,.gz,application/gzip,application/octet-stream" data-change="import-file" hidden></label></section>`;
}

function renderBox(box) {
  const side = (s) => `<h3>${esc(s.team)} · ${s.score}</h3>${table([
    { label: "Player", value: (p) => p.name }, { label: "Pos", value: (p) => p.pos },
    { label: "MIN", num: true, value: (p) => p.min }, { label: "PTS", num: true, value: (p) => p.pts }, { label: "REB", num: true, value: (p) => p.reb },
    { label: "AST", num: true, value: (p) => p.ast }, { label: "STL", num: true, value: (p) => p.stl }, { label: "BLK", num: true, value: (p) => p.blk },
    { label: "TO", num: true, value: (p) => p.tov }, { label: "FG", num: true, value: (p) => p.fg }, { label: "3P", num: true, value: (p) => p.tp }, { label: "FT", num: true, value: (p) => p.ft },
  ], [...s.players, s.total], { rowClass: (p) => (p.name === "Team" ? "total" : "") })}`;
  return `<div class="overlay" data-action="close-modal"><div class="dialog" role="dialog" aria-modal="true" aria-label="Box score" data-stop>
    <div class="dialog-head"><h2>${esc(box.date)} · Final ${esc(box.result)}</h2><button class="ghost" data-action="close-modal">Close</button></div>
    ${side(box.away)}${side(box.home)}</div></div>`;
}

// ---------------------------------------------------------------------------
// Loading data for the current view
// ---------------------------------------------------------------------------

async function loadView() {
  if (screen !== "game") return;
  if (view === "dashboard" || view === "schedule") {
    const result = await run("schedule");
    if (result) cache.schedule = result.data;
  } else if (view === "roster") {
    const [teams, roster] = await Promise.all([run("teams"), run("roster", rosterTeam)]);
    if (teams && roster) { cache.teams = teams.data; cache.roster = roster.data; }
  } else if (view === "standings") {
    const result = await run("standings");
    if (result) cache.standings = result.data;
  } else if (view === "saves") {
    saves = await store.list();
  }
  render(true);
}

async function showGame(state) {
  game = state;
  screen = "game";
  view = "dashboard";
  cache = {};
  rosterTeam = null;
  simLog = [];
  render();
  await loadView();
}

async function autosave() {
  const result = await run("export_save");
  if (!result) return;
  await store.put({ name: AUTOSAVE, savedAt: new Date().toISOString(), summary: result.data.summary, data: result.data.data });
}

function base64ToBytes(text) {
  const raw = atob(text);
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
  return bytes;
}

function bytesToBase64(bytes) {
  let text = "";
  for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(text);
}

function download(name, data) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([base64ToBytes(data)], { type: "application/gzip" }));
  link.download = `${name.replace(/[^\w .-]/g, "_")}.rlsave`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

// ---------------------------------------------------------------------------
// What the buttons do
// ---------------------------------------------------------------------------

const actions = {
  async "new-game"() {
    const result = await working("Creating a league...", () => run("new_league"));
    if (!result) return;
    draft = { data: result.data, level: "Easy", step: "difficulty" };
    screen = "new";
    render();
  },
  async reroll() {
    const result = await working("Creating a league...", () => run("new_league"));
    if (result) { draft.data = result.data; render(); }
  },
  "pick-difficulty"(el) { draft.level = el.dataset.level; draft.step = "team"; render(); },
  "difficulty-back"() { draft.step = "difficulty"; render(); },
  async "choose-team"(el) {
    const result = await working("Starting your game...", () => run("choose_team", el.dataset.id, draft.level));
    if (!result) return;
    await showGame(result.data);
    await autosave();
  },
  async home() {
    if (screen === "game" && !confirm("Go back to the main menu? Unsaved progress since your last save is lost.")) return;
    screen = "start";
    saves = await store.list();
    render();
  },
  async view(el) {
    view = el.dataset.view;
    render();
    await loadView();
  },
  sort(el) {
    const key = el.dataset.key;
    sort = { key, dir: sort.key === key ? -sort.dir : (key === "name" || key === "position" || key === "archetype" ? 1 : -1) };
    render(true);
  },
  async sim(el) {
    const mode = el.dataset.mode;
    if (mode === "season" && !confirm("Simulate the rest of the regular season?")) return;
    const result = await working("Simulating...", () => run("sim", mode));
    if (!result) return;
    game = result.data;
    simLog = result.log;
    cache = {};
    render();
    await loadView();
  },
  async "quick-offseason"() {
    const before = game.season;
    const result = await working("Running the playoffs, draft and free agency...", () => run("quick_offseason"));
    if (!result) return;
    game = result.data;
    simLog = [`The ${game.season_label} season is about to begin.`, game.champions.length ? `Last champion: ${game.champions[game.champions.length - 1]}` : ""].filter(Boolean);
    cache = {};
    render();
    await loadView();
    if (game.season !== before) await autosave();
  },
  async box(el) {
    const result = await run("box_score", Number(el.dataset.index));
    if (result) { modal = renderBox(result.data); render(true); }
  },
  "close-modal"(el, event) {
    if (event && event.target.closest("[data-stop]") && !event.target.closest("[data-action='close-modal']")) return;
    modal = "";
    render(true);
  },
  async "load-slot"(el) {
    const record = await store.get(el.dataset.name);
    if (!record) return toast("That save is gone.");
    const result = await working("Loading...", () => run("import_save", record.data));
    if (result) await showGame(result.data);
  },
  async "export-slot"(el) {
    const record = await store.get(el.dataset.name);
    if (record) download(record.name, record.data);
  },
  async "delete-slot"(el) {
    if (!confirm(`Delete the save "${el.dataset.name}"?`)) return;
    await store.remove(el.dataset.name);
    saves = await store.list();
    render(true);
  },
};

const changes = {
  async "roster-team"(el) {
    rosterTeam = el.value;
    await loadView();
  },
  async "import-file"(el) {
    const file = el.files[0];
    el.value = "";
    if (!file) return;
    const data = bytesToBase64(new Uint8Array(await file.arrayBuffer()));
    const summary = await run("save_summary", data);
    if (!summary) return;
    const result = await working("Loading...", () => run("import_save", data));
    if (result) await showGame(result.data);
  },
};

const submits = {
  async "save-slot"(form) {
    const name = new FormData(form).get("name").trim();
    if (!name) return;
    const existing = saves.some((s) => s.name === name);
    if (existing && !confirm(`Replace the save "${name}"?`)) return;
    const result = await run("export_save");
    if (!result) return;
    await store.put({ name, savedAt: new Date().toISOString(), summary: result.data.summary, data: result.data.data });
    saves = await store.list();
    toast(`Saved "${name}".`);
    render(true);
  },
};

app.addEventListener("click", async (event) => {
  const el = event.target.closest("[data-action]");
  if (!el || busy) return;
  await actions[el.dataset.action]?.(el, event);
});
app.addEventListener("change", async (event) => {
  const el = event.target.closest("[data-change]");
  if (el && !busy) await changes[el.dataset.change]?.(el);
});
app.addEventListener("submit", async (event) => {
  const form = event.target.closest("[data-submit]");
  if (!form) return;
  event.preventDefault();
  if (!busy) await submits[form.dataset.submit]?.(form);
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && modal) { modal = ""; render(true); }
});

// ---------------------------------------------------------------------------
// Start up
// ---------------------------------------------------------------------------

async function boot() {
  render();
  engine = new Engine((text) => { loadingText = text; if (screen === "loading") render(); });
  try {
    await engine.init();
  } catch (error) {
    loadingText = `The game engine couldn't start: ${error.message}. Check your connection and reload the page.`;
    render();
    return;
  }
  saves = await store.list();
  screen = "start";
  render();
  window.rowe = { engine };   // handy in the browser console
}

boot();
