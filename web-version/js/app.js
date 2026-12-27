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
const SETTINGS_KEY = "rowe-league-settings";

let engine = null;
let screen = "loading";          // loading | start | new | game
let loadingText = "Loading Rowe League...";
let busy = "";                   // text shown over the page while the engine works
let game = null;                 // the engine's state() for the game in progress
let view = "dashboard";          // dashboard | roster | standings | schedule | saves
let simLog = [];                 // what the engine reported after the last action
let draft = null;                // the new-game setup: {data, level, step}
let cache = {};                  // data for the current view
let rosterTeam = null;
let picksTeam = null;           // team id shown on the roster screen (null = your team)
let sort = { key: "ovr", dir: -1 };
let saves = [];
let modal = "";
let question = null;             // the yes/no dialog being shown: {title, message, ok, danger, resolve}
let leagueTab = "leaders";      // players | leaders | teamstats | race | payroll | history | awards
let statsTeam = null;
let tradeTab = "propose";        // propose | offers | picks | log
let trade = { teamId: "", assets: null, give: new Set(), get: new Set(), givePicks: new Set(), getPicks: new Set(), preview: null };
let lastSeries = null;           // the series dialog the box score was opened from
let draftFilter = { position: "", sign: true };
let faFilter = { position: "", fits: false, text: "" };
let settings = loadSettings();   // kept in this browser: {stopOnOffers}
let autosaveText = "";           // what the header says about the last autosave
let autosaveTimer = null;
let rosterMode = "players";      // players | depth
let playerFilter = { text: "", team: "", position: "", free: "all" };   // the League > All players list

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function loadSettings() {
  try { return { stopOnOffers: true, ...JSON.parse(localStorage.getItem(SETTINGS_KEY) || "{}") }; } catch (error) { return { stopOnOffers: true }; }
}

function saveSettings() {
  try { localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings)); } catch (error) { /* storage blocked: the setting lasts for this visit */ }
}

/** The "pause for trade offers" checkbox, shown where you sim and on the offers screen. */
function offerSetting() {
  return `<label class="check"><input type="checkbox" data-change="stop-offers" ${settings.stopOnOffers ? "checked" : ""}> Pause simulations when a CPU team sends me a trade offer</label>
    ${settings.stopOnOffers ? "" : `<p class="muted small">Offers still arrive and wait on the Trades tab until they expire. Simulations won't stop for them.</p>`}`;
}

// Dollar amounts the engine writes out in full ("$94,841,579") are shown short ("$94.8M").
const shortMoney = (text) => String(text).replace(/\$(\d{1,3}(?:,\d{3}){2,})/g, (_, n) => `$${(Number(n.replace(/,/g, "")) / 1_000_000).toFixed(1)}M`);
const esc = (value) => shortMoney(value).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function money(amount) {
  if (Math.abs(amount) >= 1_000_000) return `$${(amount / 1_000_000).toFixed(1)}M`;
  return `$${Math.round(amount / 1000)}K`;
}

function toast(text) {
  toastBox.textContent = shortMoney(text);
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
  app.innerHTML = body + modal + questionHtml() + (busy ? `<div class="busy"><div class="spinner"></div><p>${esc(busy)}</p></div>` : "");
  window.scrollTo(0, keepScroll ? y : 0);
  if (question) app.querySelector("[data-action=answer-yes]")?.focus();
}

/** Asks a yes/no question in a dialog on the page (not the browser's pop-up). Resolves true for OK and false for Cancel.
 *  With an alt button there is a third answer: it resolves "alt". */
function ask(message, { title = "Are you sure?", ok = "OK", danger = false, alt = "" } = {}) {
  return new Promise((resolve) => {
    question = { title, message, ok, danger, alt, resolve };
    render(true);
  });
}

function answer(yes) {  // true, false or "alt"
  const q = question;
  question = null;
  render(true);
  q?.resolve(yes);
}

function questionHtml() {
  if (!question) return "";
  const q = question;
  return `<div class="overlay confirm-overlay"><div class="dialog narrow-dialog" role="alertdialog" aria-modal="true" aria-labelledby="ask-title" aria-describedby="ask-text">
    <h2 id="ask-title">${esc(q.title)}</h2><p id="ask-text">${esc(q.message)}</p>
    <div class="sim-buttons"><button class="${q.danger ? "danger" : "primary"}" data-action="answer-yes">${esc(q.ok)}</button>${q.alt ? `<button data-action="answer-alt">${esc(q.alt)}</button>` : ""}<button class="ghost" data-action="answer-no">Cancel</button></div></div></div>`;
}

function table(columns, rows, { sortable = false, rowClass = () => "", wrap = false } = {}) {
  const head = columns.map((c) => {
    const label = esc(c.label);
    const arrow = sortable && sort.key === c.key ? (sort.dir < 0 ? " ▾" : " ▴") : "";
    return sortable && c.sortable !== false
      ? `<th class="${c.num ? "num" : ""}"><button class="th" data-action="sort" data-key="${c.key}">${label}${arrow}</button></th>`
      : `<th class="${c.num ? "num" : ""}">${label}</th>`;
  }).join("");
  const body = rows.map((row) => `<tr class="${rowClass(row)}">${columns.map((c) => `<td class="${c.num ? "num" : ""}">${c.html ? c.html(row) : esc(c.value(row))}</td>`).join("")}</tr>`).join("");
  return `<div class="table-wrap ${wrap ? "wrap" : ""}"><table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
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
    <details class="card howto"><summary>How to play</summary>
      <p>You are the general manager of one team in a 24-team league. You don't play the games. You build the roster and the simulation does the rest.</p>
      <ul>
        <li><b>Regular season:</b> 60 games. Simulate a game, a week, a month, or to the trade deadline (mid-January). Trades close after the deadline.</li>
        <li><b>Playoffs:</b> 7 teams per conference make it. The top seed gets a first-round bye. Click any series in the bracket to see its games.</li>
        <li><b>Draft:</b> a lottery sets the top picks. Pick a prospect or auto-pick. Your drafted rookies need a roster spot.</li>
        <li><b>Contracts:</b> players whose contracts run out need a decision. They may refuse an offer if they don't like your team's chances, their role or the money.</li>
        <li><b>Free agency:</b> sign players before the season. You need 10 to 15 players. The CPU teams sign players every day, so good ones go quickly.</li>
        <li><b>Money:</b> the soft cap is $140M. You can exceed it to re-sign your own players, but a payroll over $165M is taxed.</li>
        <li><b>Trades:</b> propose deals with draft picks included. CPU teams also send you offers, and a simulation stops when one arrives.</li>
      </ul></details>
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

const PHASE_TABS = { "Playoffs": "Playoffs", "Draft": "Draft and Contracts", "Free Agency": "Free Agency" };

function tabList() {
  const tabs = [["dashboard", "Dashboard"]];
  if (PHASE_TABS[game.phase]) tabs.push(["phase", PHASE_TABS[game.phase]]);
  const offers = game.offers ? ` (${game.offers})` : "";
  return tabs.concat([["roster", "Roster"], ["trades", `Trades${offers}`], ["standings", "Standings"], ["schedule", "Schedule"], ["league", "League"], ["saves", "Saves"]]);
}

function renderGame() {
  const tabs = tabList().map(([id, label]) => `<button class="tab ${view === id ? "active" : ""}" data-action="view" data-view="${id}">${label}</button>`).join("");
  return `<header class="topbar">
      <div><span class="team-name">${esc(game.team.name)}</span> <span class="record">${game.team.wins}-${game.team.losses}</span></div>
      <div class="meta">${esc(game.date)} · ${esc(game.phase)} · ${esc(game.difficulty)}<span class="autosave">${autosaveText ? ` · ${esc(autosaveText)}` : ""}</span></div>
      <button class="ghost" data-action="home">Menu</button>
    </header>
    <nav class="tabs" aria-label="Sections">${tabs}</nav>
    <main class="page ${view === "phase" && game.phase === "Playoffs" ? "wide" : ""}">${{ dashboard: renderDashboard, phase: renderPhase, roster: renderRoster, trades: renderTrades, league: renderLeague, standings: renderStandings, schedule: renderSchedule, saves: renderSaves }[view]()}</main>`;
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

function offseasonText() {
  if (game.phase === "Playoffs") return "The regular season is over. The playoffs are on.";
  if (game.phase === "Draft") return game.draft_done ? `The draft is finished. ${game.expired ? `${game.expired} of your players need a contract decision before free agency opens.` : "Free agency can open."}` : "The draft is next.";
  return `Free agency is open. You have ${game.roster_count} players and need at least ${game.min_roster} before the season starts.`;
}

function renderDashboard() {
  const banners = game.banners.map((b) => `<div class="banner">${esc(b)}</div>`).join("")
    + (game.offers ? `<div class="banner">You have ${game.offers} trade offer${game.offers === 1 ? "" : "s"} waiting. <button class="link" data-action="open-offers">View offers</button></div>` : "");
  const sim = cache.schedule || { played: [], upcoming: [] };
  const play = game.can_sim ? `<div class="sim-buttons">
        <button class="primary" data-action="sim" data-mode="game">Sim to your next game</button>
        <button data-action="sim" data-mode="week">Sim 1 week</button>
        <button data-action="sim" data-mode="month">Sim 30 days</button>
        ${game.can_sim_to_deadline ? `<button data-action="sim" data-mode="deadline">Sim to the day before the trade deadline</button>` : ""}
        <button data-action="sim" data-mode="season">Sim the rest of the regular season</button></div>`
    : `<p>${esc(offseasonText())}</p>
       <div class="sim-buttons"><button class="primary" data-action="view" data-view="phase">Go to ${esc(PHASE_TABS[game.phase])}</button>
       <button class="ghost" data-action="quick-offseason">Skip the rest of the offseason (automatic)</button></div>`;
  const champion = game.champions.length ? `<p class="muted">Last champion: ${esc(game.champions[game.champions.length - 1])}</p>` : "";
  return `${banners}
    <div class="cards">
      <div class="card stat"><span class="label">Record</span><span class="value">${game.team.wins}-${game.team.losses}</span><span class="muted small">${game.games_left} games left</span></div>
      <div class="card stat"><span class="label">${esc(game.season_label)} · ${esc(game.phase)}</span><span class="value small-value">${esc(game.date)}</span><span class="muted small">${esc(game.next)}</span></div>
      <div class="card stat"><span class="label">Payroll</span><span class="value">${money(game.payroll)}</span><span class="muted small">${esc(game.cap_text)}</span></div>
      <div class="card stat"><span class="label">Roster</span><span class="value">${game.roster_count} / ${game.max_roster}</span><span class="muted small">Team OVR ${game.team.ovr.toFixed(1)}</span></div>
    </div>
    <section class="card"><h2>${esc(game.action)}</h2>${play}${game.trading_open ? offerSetting() : ""}${champion}</section>
    ${simLog.length ? `<section class="card" aria-live="polite"><h2>What happened</h2><ul class="log">${simLog.map((l) => `<li>${esc(l)}</li>`).join("")}</ul></section>` : ""}
    <div class="two-col">
      <section class="card"><h2>Recent results</h2>${gameRows(sim.played.slice(0, 5), "No games played yet.")}</section>
      <section class="card"><h2>Coming up</h2>${gameRows(sim.upcoming.slice(0, 5), "No games left this season.")}</section>
    </div>`;
}

/** Sorts rows by the chosen column. A column the rows don't have falls back to OVR, so switching screens never breaks the sort. */
function sortRows(rows, fallback = "ovr") {
  const key = rows.length && rows[0][sort.key] !== undefined ? sort.key : fallback;
  return [...rows].sort((a, b) => {
    const x = a[key], y = b[key];
    return (typeof x === "string" ? x.localeCompare(y) : x - y) * sort.dir;
  });
}

function rosterNav() {
  return `<div class="subtabs">${[["players", "Players"], ["depth", "Depth chart"]].map(([id, label]) => `<button class="subtab ${rosterMode === id ? "active" : ""}" data-action="roster-mode" data-mode="${id}">${label}</button>`).join("")}</div>`;
}

function rosterToolbar(team, extra = "") {
  const options = (cache.teams || []).map((t) => `<option value="${t.id}" ${t.id === team.id ? "selected" : ""}>${esc(t.name)}${t.user ? " (you)" : ""}</option>`).join("");
  return `<div class="toolbar"><label>Team <select data-change="roster-team">${options}</select></label>${extra}</div>`;
}

function renderRoster() {
  if (!cache.roster) return rosterNav() + `<p class="muted">Loading...</p>`;
  if (rosterMode === "depth") return rosterNav() + renderDepth();
  const { team, players } = cache.roster;
  const rows = sortRows(players);
  return rosterNav() + rosterToolbar(team, `<span class="muted">${esc(team.conference)} · ${esc(team.division)} · ${team.wins}-${team.losses} · Team OVR ${team.ovr.toFixed(1)} · Payroll ${money(team.payroll)} · ${esc(team.cap_text)}${team.dead_cap ? ` · Dead cap ${money(team.dead_cap)}` : ""}</span>`) +
    table([
      { key: "name", label: "Player", value: (p) => p.name },
      { key: "position", label: "Pos", value: (p) => p.position },
      { key: "age", label: "Age", num: true, value: (p) => p.age },
      { key: "ovr", label: "OVR", num: true, value: (p) => p.ovr },
      { key: "pot_rank", label: "Pot", value: (p) => p.potential },
      { key: "archetype", label: "Archetype", value: (p) => p.archetype },
      { key: "salary", label: "Salary", num: true, value: (p) => money(p.salary) },
      { key: "years", label: "Yrs", num: true, html: (p) => p.expired ? `<span class="tag">expired</span>` : p.years },
      { key: "minutes", label: "Min", num: true, value: (p) => Math.round(p.minutes) },
      { key: "ppg", label: "PPG", num: true, value: (p) => (p.games ? p.ppg.toFixed(1) : "-") },
      { key: "rpg", label: "RPG", num: true, value: (p) => (p.games ? p.rpg.toFixed(1) : "-") },
      { key: "apg", label: "APG", num: true, value: (p) => (p.games ? p.apg.toFixed(1) : "-") },
    ], rows, { sortable: true, rowClass: (p) => (p.expired ? "expired" : "") });
}

/** The depth chart: one card per position with the players who play it and their minutes there. */
function renderDepth() {
  const d = cache.depth;
  if (!d) return `<p class="muted">Loading...</p>`;
  const cards = d.positions.map((pos) => `<section class="card depth ${pos.need ? "need" : ""}">
      <h3>${pos.position} <span class="muted small">depth ${pos.depth.toFixed(1)}${pos.need ? ` · <b>need</b>` : ""}</span></h3>
      ${pos.players.length ? table([
        { label: "#", num: true, html: (p) => `<span title="${p.role}">${p.role === "Starter" ? "<b>1</b>" : p.role === "Backup" ? "2" : "3+"}</span>` },
        { label: "Player", html: (p) => `${esc(p.name)}${p.own ? "" : ` <span class="muted small">(${esc(p.listed)})</span>`}` },
        { label: "Rating", num: true, value: (p) => p.rating },
        { label: "Min", num: true, value: (p) => p.minutes.toFixed(1) },
      ], pos.players) : `<p class="muted">Nobody plays here.</p>`}
    </section>`).join("");
  const out = d.out.length ? `<section class="card"><h3>Not in the rotation</h3>${table([
    { label: "Player", value: (p) => p.name }, { label: "Pos", value: (p) => p.position }, { label: "Age", num: true, value: (p) => p.age }, { label: "OVR", num: true, value: (p) => p.ovr },
  ], d.out)}</section>` : "";
  const note = d.needs.length ? `<b>${esc(d.team.name)} is short at ${d.needs.join(", ")}.</b> ` : "";
  return `${rosterToolbar(d.team)}<p class="muted">${note}Each position has 48 minutes a game. A player's rating is what he would be at that spot, and "(SG)" next to a name means it is not his main position. Depth counts a main-position player as 1 and a second-position player as half. Under 2 is a need. In the # column, 1 is the starter and 2 the backup.</p>
    <div class="depth-grid">${cards}</div>${out}`;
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
  const back = lastSeries ? `<button class="ghost" data-action="back-to-series">← Series</button>` : "";
  const side = (s) => `<h3>${esc(s.team)} · ${s.score}</h3>${table([
    { label: "Player", value: (p) => p.name }, { label: "Pos", value: (p) => p.pos },
    { label: "MIN", num: true, value: (p) => p.min }, { label: "PTS", num: true, value: (p) => p.pts }, { label: "REB", num: true, value: (p) => p.reb },
    { label: "AST", num: true, value: (p) => p.ast }, { label: "STL", num: true, value: (p) => p.stl }, { label: "BLK", num: true, value: (p) => p.blk },
    { label: "TO", num: true, value: (p) => p.tov }, { label: "FG", num: true, value: (p) => p.fg }, { label: "3P", num: true, value: (p) => p.tp }, { label: "FT", num: true, value: (p) => p.ft },
  ], [...s.players, s.total], { rowClass: (p) => (p.name === "Team" ? "total" : "") })}`;
  return `<div class="overlay" data-action="close-modal"><div class="dialog" role="dialog" aria-modal="true" aria-label="Box score" data-stop>
    <div class="dialog-head"><h2>${esc(box.date)} · Final ${esc(box.result)}</h2><div class="row-buttons">${back}<button class="ghost" data-action="close-modal">Close</button></div></div>
    ${side(box.away)}${side(box.home)}</div></div>`;
}

// ---------------------------------------------------------------------------
// Offseason screens: playoffs, draft and contracts, free agency
// ---------------------------------------------------------------------------

function renderPhase() {
  if (game.phase === "Playoffs") return renderPlayoffs();
  if (game.phase === "Draft") return renderDraft();
  return renderFreeAgency();
}

function seriesCard(s) {
  const line = (t, wins) => `<div class="series-team ${t.user ? "you-text" : ""} ${s.winner === t.id ? "won" : ""}"><span>${t.seed ? `(${t.seed}) ` : ""}${esc(t.name)}</span><b>${wins}</b></div>`;
  return `<div class="series ${s.user ? "yours" : ""}">${line(s.team1, s.wins1)}${line(s.team2, s.wins2)}<div class="muted small">${esc(s.status)}</div></div>`;
}

function renderPlayoffs() {
  const data = cache.playoffs;
  if (!data) return `<p class="muted">Loading...</p>`;
  const buttons = data.complete
    ? `<button class="primary" data-action="finish-playoffs">Continue to the draft</button>`
    : `<button class="primary" data-action="sim-playoffs" data-mode="game">Sim 1 day</button>
       <button data-action="sim-playoffs" data-mode="round">Sim to the end of the round</button>
       <button data-action="sim-playoffs" data-mode="finals">Sim to the Finals</button>
       <button data-action="sim-playoffs" data-mode="all">Sim the whole playoffs</button>`;
  const seeds = ["Eastern", "Western"].map((conf) => `<section><h3>${conf} seeds</h3>${table([
    { label: "#", num: true, value: (t) => t.seed }, { label: "Team", value: (t) => t.name },
    { label: "W", num: true, value: (t) => t.wins }, { label: "L", num: true, value: (t) => t.losses },
  ], data.seeds[conf], { rowClass: (t) => (t.user ? "you" : "") })}</section>`).join("");
  const status = data.complete
    ? `<p class="banner">${esc(data.champion)} are the champions.${data.user_champion ? " That's your team." : ""}</p>`
    : `<p>${esc(data.current_round)}. ${data.in_playoffs ? `Your series: ${esc(data.your_series)}.` : "Your team isn't in the playoffs right now."}</p>`;
  return `<section class="card"><h2>Playoffs</h2>${status}<div class="sim-buttons">${buttons}</div></section>
    <section class="card"><h2>Bracket</h2><p class="muted small">Select a series to see its games and box scores.</p>${bracketHtml(data)}</section>
    <details class="card"><summary>Seeds</summary><div class="two-col">${seeds}</div></details>`;
}

function bracketCard(s, label) {
  if (!s) return `<div class="series tbd"><span class="muted">${esc(label || "To be decided")}</span></div>`;
  const line = (t, wins) => `<div class="series-team ${t.user ? "you-text" : ""} ${s.winner === t.id ? "won" : s.winner ? "lost" : ""}"><span>${t.seed ? `<i>${t.seed}</i> ` : ""}${esc(t.name)}</span><b>${wins}</b></div>`;
  return `<button class="series ${s.user ? "yours" : ""} ${s.winner ? "done" : ""}" data-action="series" data-round="${s.round}" data-index="${s.index}" aria-label="${esc(s.team1.name)} versus ${esc(s.team2.name)}. ${esc(s.status)}">${line(s.team1, s.wins1)}${line(s.team2, s.wins2)}</button>`;
}

function bracketSide(data, conf, west) {
  const inRound = (r) => ((data.rounds[r] || { series: [] }).series).filter((x) => x.conference === conf);
  const r1 = inRound(0), r2 = inRound(1), r3 = inRound(2);
  const top = data.seeds[conf][0];
  const bye = `<div class="series bye ${top.user ? "yours" : ""}"><div class="series-team ${top.user ? "you-text" : ""}"><span><i>1</i> ${esc(top.name)}</span><b>bye</b></div></div>`;
  // first round series come in the order 2v7, 3v6, 4v5. The bracket reads top to bottom: bye (1 seed), 4v5, 2v7, 3v6.
  const first = [bye, bracketCard(r1[2], "4 vs 5"), bracketCard(r1[0], "2 vs 7"), bracketCard(r1[1], "3 vs 6")];
  const columns = [
    `<div class="col"><div class="col-title">First Round</div><div class="pair">${first[0]}${first[1]}</div><div class="pair">${first[2]}${first[3]}</div></div>`,
    `<div class="col"><div class="col-title">Conf. Semifinals</div><div class="pair">${bracketCard(r2[0])}${bracketCard(r2[1])}</div></div>`,
    `<div class="col"><div class="col-title">${conf} Finals</div><div class="single">${bracketCard(r3[0])}</div></div>`,
  ];
  return `<div class="side ${west ? "west" : "east"}">${columns.join("")}</div>`;
}

function bracketHtml(data) {
  const finals = (data.rounds[3] || { series: [] }).series[0];
  const champ = data.champion ? `<div class="champion">${esc(data.champion)}<span>Champions</span></div>` : "";
  return `<div class="bracket-scroll"><div class="bracket">${bracketSide(data, "Eastern", false)}
    <div class="side center"><div class="col"><div class="col-title">Finals</div><div class="single center-slot">${champ}${bracketCard(finals, "East champion vs West champion")}</div></div></div>
    ${bracketSide(data, "Western", true)}</div></div>`;
}

/** Your depth at each position during the draft, with the short positions shaded. */
function draftNeeds(n) {
  const list = n.needs.length ? `You are short at ${n.needs.join(", ")}.` : "You have no positional needs.";
  return `<div class="table-wrap needs"><table><thead><tr><th>Your depth</th>${POS_LIST.map((pos) => `<th class="num">${pos}</th>`).join("")}</tr></thead>
    <tbody><tr><th scope="row">Players</th>${POS_LIST.map((pos) => `<td class="num ${n.needs.includes(pos) ? "short" : ""}">${n.depth[pos].toFixed(1)}</td>`).join("")}</tr></tbody></table></div>
    <p class="muted small">${list} Under 2 is a need (shaded). Players whose contracts have run out aren't counted. Prospects whose main position is a need are tagged.</p>`;
}

function rookieTable(list, buttonLabel, needs = null) {
  const rows = list.filter((p) => !draftFilter.position || p.position === draftFilter.position);
  return table([
    { label: "Player", value: (p) => p.name },
    { label: "Pos", html: (p) => `${esc(p.position)}${needs && needs.needs.includes(p.position.split("/")[0]) ? ` <span class="tag need" title="Fills a position you are short at">need</span>` : ""}` },
    { label: "Age", num: true, value: (p) => p.age }, { label: "OVR", num: true, value: (p) => p.ovr },
    { label: "Pot", value: (p) => p.potential }, { label: "Archetype", value: (p) => p.archetype },
    { label: "", html: (p) => `<button class="primary" data-action="draft-pick" data-id="${p.id}">${buttonLabel}</button>` },
  ], rows);
}

function contractsSection(c) {
  const expired = c.expired.map((p) => `<form class="contract" data-submit="contract-offer" data-id="${p.id}">
      <div class="contract-info"><b>${esc(p.name)}</b> <span class="muted">${esc(p.position)} · Age ${p.age} · OVR ${p.ovr} · Pot ${esc(p.potential)} · was ${money(p.salary)}</span>
        <div class="muted small">He asks ${money(p.ask_salary)} for ${p.ask_years} year${p.ask_years === 1 ? "" : "s"}. He ${esc(p.motivation)}.</div></div>
      <label>Salary ($M) <input name="salary" type="number" step="0.01" min="0.5" value="${(p.ask_salary / 1_000_000).toFixed(2)}" required></label>
      <label>Years <select name="years">${[1, 2, 3, 4, 5].map((y) => `<option ${y === p.ask_years ? "selected" : ""}>${y}</option>`).join("")}</select></label>
      <div class="row-buttons"><button class="primary">Offer</button><button type="button" data-action="contract-ask" data-id="${p.id}">What would it take?</button>
        <button type="button" class="ghost danger" data-action="contract-release" data-id="${p.id}">Let him go</button></div></form>`).join("");
  const final = c.final_year.length ? `<h3>Last year of the deal</h3>${table([
    { label: "Player", value: (p) => p.name }, { label: "Pos", value: (p) => p.position }, { label: "Age", num: true, value: (p) => p.age },
    { label: "OVR", num: true, value: (p) => p.ovr }, { label: "Salary", num: true, value: (p) => money(p.salary) }, { label: "He", value: (p) => p.motivation },
  ], c.final_year)}` : "";
  return `<section class="card"><h2>Contracts</h2>
    ${c.expired.length ? `<p>These players' contracts have run out. Decide on each one before free agency opens. You can go over the cap to re-sign your own players. Payroll ${money(c.payroll)} (cap ${money(c.cap)}, tax line ${money(c.tax_line)}).</p>${expired}` : `<p class="muted">No contracts need a decision.</p>`}
    ${final}</section>`;
}

function renderDraft() {
  const d = cache.draft;
  if (!d) return `<p class="muted">Loading...</p>`;
  let draftHtml;
  if (!d.started && !d.done) {
    draftHtml = `<p>The ${d.year} draft: a lottery decides the top picks among the teams that missed the playoffs, then both rounds run. The CPU teams pick until it is your turn.</p>
      <p class="muted small">A draft in progress can't be saved, so finish it in one sitting.</p>
      <button class="primary" data-action="draft-start">Start the draft</button>`;
  } else if (d.done && !d.started) {
    draftHtml = `<p>The ${d.year} draft is finished.</p>`;
  } else if (!d.done) {
    const full = d.roster_count >= d.max_roster;
    const positions = ["", "PG", "SG", "SF", "PF", "C"].map((x) => `<option value="${x}" ${draftFilter.position === x ? "selected" : ""}>${x || "All positions"}</option>`).join("");
    draftHtml = `<p><b>${esc(d.pick_label)}</b> of ${d.total_picks}. ${d.your_turn ? "You are on the clock." : `On the clock: ${esc(d.on_clock)}.`}
      Your remaining picks: ${d.your_picks.join(", ") || "none"}. Lottery top picks: ${d.lottery.map(esc).join(", ")}.</p>
      ${d.recent.length ? `<details open><summary>Picks since your last turn (${d.recent.length})</summary><ul class="log">${d.recent.map((l) => `<li>${esc(l)}</li>`).join("")}</ul></details>` : ""}
      <div class="toolbar"><label>Position <select data-change="draft-position">${positions}</select></label>
        <label class="check"><input type="checkbox" data-change="draft-sign" ${draftFilter.sign ? "checked" : ""}> Sign the player I draft (uncheck to send him to free agency)</label>
        <button data-action="draft-auto">Auto-pick the best available</button><button class="ghost" data-action="draft-pass">Pass</button></div>
      ${full ? `<div class="banner">Your roster is full (${d.max_roster}). Release a player to sign a rookie. Released salary stays on your cap.<div class="row-buttons wrap">${d.signable.map((p) => `<button class="ghost danger" data-action="release" data-id="${p.id}" data-name="${esc(p.name)}">Release ${esc(p.name)} (${p.ovr}, ${money(p.salary)})</button>`).join("")}</div></div>` : ""}
      ${draftNeeds(d.needs)}
      ${rookieTable(d.prospects, "Draft", d.needs)}`;
  } else {
    draftHtml = `<p>The ${d.year} draft is finished.</p>`;
  }
  const picks = d.picks && d.picks.length ? `<section class="card"><h2>Draft results</h2>${table([
    { label: "Pick", num: true, value: (x) => x.pick }, { label: "Team", value: (x) => x.team }, { label: "Player", value: (x) => x.player.name },
    { label: "Pos", value: (x) => x.player.position }, { label: "Age", num: true, value: (x) => x.player.age }, { label: "OVR", num: true, value: (x) => x.player.ovr },
    { label: "Pot", value: (x) => x.player.potential }, { label: "Salary", num: true, value: (x) => money(x.salary) },
  ], d.picks.slice().reverse(), { rowClass: (x) => (x.user ? "you" : "") })}</section>` : "";
  const ready = d.done && !cache.contracts.expired.length;
  const open = d.done ? `<section class="card"><h2>Free agency</h2>${ready
    ? `<p>All contracts are settled. You have ${cache.contracts.roster_count} players under contract.</p><button class="primary" data-action="open-fa">Open free agency</button>`
    : `<p>Free agency opens once you've decided on every player whose contract has run out.</p>`}</section>` : "";
  return `<section class="card"><h2>${d.year} Draft</h2>${draftHtml}</section>
    ${d.done ? contractsSection(cache.contracts) : ""}${open}${picks}`;
}

function renderFreeAgency() {
  const f = cache.fa;
  if (!f) return `<p class="muted">Loading...</p>`;
  const text = faFilter.text.trim().toLowerCase();
  const rows = f.players.filter((p) => (!faFilter.position || p.position === faFilter.position) && (!faFilter.fits || p.fits) && (!text || p.name.toLowerCase().includes(text)));
  const key = ["name", "position", "age", "ovr", "pot_rank", "archetype", "salary", "years"].includes(sort.key) ? sort.key : "ovr";
  const sorted = rows.slice().sort((a, b) => {
    const x = a[key], y = b[key];
    return (typeof x === "string" ? x.localeCompare(y) : x - y) * sort.dir;
  });
  const shown = sorted.slice(0, 100);
  const positions = ["", "PG", "SG", "SF", "PF", "C"].map((x) => `<option value="${x}" ${faFilter.position === x ? "selected" : ""}>${x || "All positions"}</option>`).join("");
  const low = f.roster_count < f.min_roster;
  return `<section class="card"><h2>Free agency · ${esc(game.date)}</h2>
      <p>Roster ${f.roster_count}/${f.max_roster}${low ? ` <b>(you need at least ${f.min_roster} before the season starts)</b>` : ""} · Payroll ${money(f.payroll)} · Cap space ${money(f.cap_space)}</p>
      <div class="sim-buttons"><button class="primary" data-action="fa-advance" data-days="1">Advance 1 day</button><button data-action="fa-advance" data-days="7">Advance 7 days</button>
        <button data-action="fa-advance" data-days="0">Skip to the end of free agency</button></div>
      <p class="muted small">The CPU teams sign players every day. A player decides whether he wants to join based on your chances to win, his role and the money.</p></section>
    <div class="toolbar"><label>Position <select data-change="fa-position">${positions}</select></label>
      <label>Search <input data-change="fa-text" value="${esc(faFilter.text)}" placeholder="Name"></label>
      <label class="check"><input type="checkbox" data-change="fa-fits" ${faFilter.fits ? "checked" : ""}> Only players I can fit</label>
      <span class="muted">${rows.length} player${rows.length === 1 ? "" : "s"}${rows.length > shown.length ? ` (showing the top ${shown.length})` : ""}</span></div>
    ${table([
      { key: "name", label: "Player", value: (p) => p.name }, { key: "position", label: "Pos", value: (p) => p.position },
      { key: "age", label: "Age", num: true, value: (p) => p.age }, { key: "ovr", label: "OVR", num: true, value: (p) => p.ovr },
      { key: "pot_rank", label: "Pot", value: (p) => p.potential }, { key: "archetype", label: "Archetype", value: (p) => p.archetype },
      { key: "salary", label: "Asking", num: true, value: (p) => money(p.salary) }, { key: "years", label: "Yrs", num: true, value: (p) => p.years },
      { label: "", html: (p) => `<button class="${p.fits ? "primary" : ""}" data-action="sign" data-id="${p.id}">Sign</button>` },
    ], shown, { sortable: true })}`;
}

function renderDialog(title, body, wide = false) {
  return `<div class="overlay" data-action="close-modal"><div class="dialog ${wide ? "" : "narrow-dialog"}" role="dialog" aria-modal="true" aria-label="${esc(title)}" data-stop>
    <div class="dialog-head"><h2>${esc(title)}</h2><button class="ghost" data-action="close-modal">Close</button></div>${body}</div></div>`;
}

// ---------------------------------------------------------------------------
// Trades
// ---------------------------------------------------------------------------

function tradeNav() {
  const items = [["propose", "Propose a trade"], ["offers", `Offers${game.offers ? ` (${game.offers})` : ""}`], ["picks", "Draft picks"], ["log", "Trade log"]];
  return `<div class="subtabs">${items.map(([id, label]) => `<button class="subtab ${tradeTab === id ? "active" : ""}" data-action="trade-tab" data-tab="${id}">${label}</button>`).join("")}</div>`;
}

function renderTrades() {
  if (!game.trading_open) {
    return `<section class="card"><h2>Trades</h2><p>Trading is closed during the ${esc(game.phase)} phase. It reopens at the next draft.</p></section>`;
  }
  const body = { propose: renderPropose, offers: renderOffers, picks: renderPicks, log: renderLog }[tradeTab]();
  return tradeNav() + body;
}

const POS_LIST = ["PG", "SG", "SF", "PF", "C"];

/** A table of how deep each side is at each position, now and after the trade, with the short positions marked. */
function needsPanel(a) {
  const now = a.needs;
  const after = trade.preview && !trade.preview.empty ? trade.preview.needs_after : null;
  const cell = (side, pos) => {
    const before = now[side].depth[pos];
    if (!after) return `<td class="num ${now[side].needs.includes(pos) ? "short" : ""}">${before.toFixed(1)}</td>`;
    const later = after[side].depth[pos];
    return `<td class="num ${after[side].needs.includes(pos) ? "short" : ""}">${later === before ? before.toFixed(1) : `${before.toFixed(1)} → <b>${later.toFixed(1)}</b>`}</td>`;
  };
  const row = (side, name) => `<tr><th scope="row">${esc(name)}</th>${POS_LIST.map((pos) => cell(side, pos)).join("")}</tr>`;
  const list = (side) => (after ? after[side] : now[side]).needs;
  const summary = (name, side) => `${esc(name)}: ${list(side).length ? `short at ${list(side).join(", ")}` : "no needs"}`;
  return `<section class="card needs"><h2>Positional needs${after ? " after this trade" : ""}</h2>
    <div class="table-wrap"><table><thead><tr><th></th>${POS_LIST.map((pos) => `<th class="num">${pos}</th>`).join("")}</tr></thead><tbody>${row("you", "You")}${row("them", a.team.name)}</tbody></table></div>
    <p class="muted small">Depth by position: a main-position player counts 1, a second-position player counts half. Under 2 is a need (shaded). ${summary("You", "you")}. ${summary(a.team.name, "them")}.</p></section>`;
}

/** Marks a player who plays a position the other side is short at. */
function fillsNeed(p, needs) {
  const mine = p.position.split("/");
  return mine.some((pos) => needs.includes(pos));
}

function assetTable(side, kind, data, selected) {
  const rows = data.players;
  // a player you send fills a need on their team, and a player you receive fills a need on yours
  const otherNeeds = trade.assets.needs[side === "give" ? "them" : "you"].needs;
  const needTitle = side === "give" ? "Fills a position this team is short at" : "Fills a position you are short at";
  const players = table([
    { label: "", html: (p) => `<input type="checkbox" aria-label="Include ${esc(p.name)}" data-change="trade-toggle" data-side="${side}" data-kind="player" data-id="${p.id}" ${selected.has(p.id) ? "checked" : ""} ${p.tradeable ? "" : "disabled"}>` },
    { label: "Player", html: (p) => `${esc(p.name)}${p.tradeable ? "" : ` <span class="tag" title="${esc(p.reason)}">${esc(p.reason)}</span>`}` },
    { label: "Pos", html: (p) => `${esc(p.position)}${fillsNeed(p, otherNeeds) ? ` <span class="tag need" title="${esc(needTitle)}">need</span>` : ""}` }, { label: "Age", num: true, value: (p) => p.age }, { label: "OVR", num: true, value: (p) => p.ovr },
    { label: "Pot", value: (p) => p.potential }, { label: "Salary", num: true, value: (p) => money(p.salary) }, { label: "Yrs", num: true, value: (p) => p.years },
    { label: "Value", num: true, value: (p) => p.value },
  ], rows, { rowClass: (p) => (p.tradeable ? "" : "expired") });
  const pickSet = side === "give" ? trade.givePicks : trade.getPicks;
  const picks = data.picks.length ? `<h3>Draft picks</h3>${table([
    { label: "", html: (p) => `<input type="checkbox" aria-label="Include ${esc(p.label)}" data-change="trade-toggle" data-side="${side}" data-kind="pick" data-id="${p.key}" ${pickSet.has(p.key) ? "checked" : ""}>` },
    { label: "Pick", value: (p) => p.label }, { label: "Value", num: true, value: (p) => p.value },
  ], data.picks)}` : "";
  return players + picks;
}

function tradeSummary() {
  const a = trade.assets, p = trade.preview;
  const names = (ids, list) => list.filter((x) => ids.has(x.id)).map((x) => x.name);
  const pickNames = (keys, list) => list.filter((x) => keys.has(x.key)).map((x) => x.label + " pick");
  const send = [...names(trade.give, a.you.players), ...pickNames(trade.givePicks, a.you.picks)];
  const get = [...names(trade.get, a.them.players), ...pickNames(trade.getPicks, a.them.picks)];
  const roster = p ? `<p class="muted small">Your roster after: ${p.your_roster_after} · ${esc(a.team.name)} after: ${p.their_roster_after}. Your payroll after: ${money(p.your_payroll_after)} · theirs: ${money(p.their_payroll_after)}.</p>` : "";
  const after = p && !p.empty ? p.needs_after : null;
  const short = (side) => (after[side].needs.length ? `short at ${after[side].needs.join(", ")}` : "no needs");
  const needsLine = after ? `<p class="muted small">Positional needs after: you ${short("you")} · ${esc(a.team.name)} ${short("them")}.</p>` : "";
  return `<section class="card sticky"><h2>Your proposal</h2>
    <div class="two-col"><div><b>You send</b><div>${send.length ? send.map(esc).join(", ") : "<span class=\"muted\">nothing</span>"}</div></div>
      <div><b>You receive</b><div>${get.length ? get.map(esc).join(", ") : "<span class=\"muted\">nothing</span>"}</div></div></div>
    ${p && !p.empty ? `<p>Value you offer: <b>${p.offered}</b> · Value you ask for: <b>${p.requested}</b></p>${roster}${needsLine}` : ""}
    <div class="sim-buttons"><button class="primary" data-action="trade-submit" ${send.length + get.length ? "" : "disabled"}>Submit proposal</button><button class="ghost" data-action="trade-clear">Clear</button></div></section>`;
}

function renderPropose() {
  const teams = (cache.teams || []).filter((t) => !t.user);
  const options = [`<option value="">Choose a team</option>`].concat(teams.map((t) => `<option value="${t.id}" ${t.id === trade.teamId ? "selected" : ""}>${esc(t.name)} · ${esc(t.tier)} · ${t.wins}-${t.losses}</option>`)).join("");
  const picker = `<div class="toolbar"><label>Trade with <select data-change="trade-team">${options}</select></label></div>`;
  if (!trade.teamId || !trade.assets) return `${picker}<p class="muted">Choose a team to see both rosters and draft picks. Tick the players and picks you want to send and receive. Greyed players can't be traded yet.</p>`;
  const a = trade.assets;
  return `${picker}<p class="muted">${esc(a.team.name)}: ${esc(a.team.tier)}, ${a.team.wins}-${a.team.losses}. Payroll ${money(a.team.payroll)} · ${esc(a.team.cap_text)}. "Value" is what each side counts the asset as worth.</p>
    ${needsPanel(a)}
    ${tradeSummary()}
    <div class="two-col"><section><h2>Your assets</h2>${assetTable("give", "you", a.you, trade.give)}</section>
      <section><h2>${esc(a.team.name)}</h2>${assetTable("get", "them", a.them, trade.get)}</section></div>`;
}

function assetLine(side) {
  const players = side.players.map((p) => `${esc(p.name)} (${esc(p.position)}, ${p.ovr} OVR, ${esc(p.potential)} potential, age ${p.age}, ${money(p.salary)} × ${p.years})`);
  const picks = side.picks.map((p) => `${esc(p.label)} pick`);
  return [...players, ...picks].join("<br>") || "<span class=\"muted\">nothing</span>";
}

function renderOffers() {
  const list = cache.offers;
  if (!list) return `<p class="muted">Loading...</p>`;
  const setting = `<section class="card">${offerSetting()}</section>`;
  if (!list.length) return `${setting}<section class="card"><p>No trade offers right now. Offers expire if a player in them moves, and when the trade deadline arrives.</p></section>`;
  return setting + list.map((o) => `<section class="card"><h2>${esc(o.team)} <span class="muted small">${esc(o.tier)} · ${esc(o.date)}</span></h2>
    <div class="two-col"><div><b>They send</b><div>${assetLine(o.they_send)}</div></div><div><b>They want</b><div>${assetLine(o.they_want)}</div></div></div>
    <p class="muted small">Value they send: ${o.send_value} · Value they want: ${o.want_value}</p>
    <div class="sim-buttons"><button class="primary" data-action="offer-accept" data-index="${o.index}">Accept</button><button data-action="offer-decline" data-index="${o.index}">Decline</button></div></section>`).join("");
}

function renderPicks() {
  const d = cache.picks;
  const teams = cache.teams || [];
  const options = teams.map((t) => `<option value="${t.id}" ${(picksTeam || teams.find((x) => x.user)?.id) === t.id ? "selected" : ""}>${esc(t.name)}${t.user ? " (you)" : ""}</option>`).join("");
  if (!d) return `<p class="muted">Loading...</p>`;
  return `<div class="toolbar"><label>Team <select data-change="picks-team">${options}</select></label></div>
    <section class="card"><h2>${esc(d.team)} draft picks</h2>${d.owned.length ? table([
      { label: "Pick", value: (p) => p.label }, { label: "Value", num: true, value: (p) => p.value }], d.owned) : `<p class="muted">None.</p>`}
      ${d.traded_away.length ? `<h3>Traded away</h3>${table([{ label: "Pick", value: (p) => p.label }, { label: "Now owned by", value: (p) => p.owner }], d.traded_away)}` : ""}</section>`;
}

function renderLog() {
  const list = cache.log;
  if (!list) return `<p class="muted">Loading...</p>`;
  if (!list.length) return `<section class="card"><p class="muted">No trades yet.</p></section>`;
  return `<section class="card"><h2>Trade log</h2>${table([{ label: "Date", value: (t) => t.date }, { label: "Trade", value: (t) => t.text }], list, { wrap: true })}</section>`;
}

async function reloadPreview() {
  if (!trade.teamId) return;
  const result = await run("trade_preview", trade.teamId, [...trade.give], [...trade.givePicks], [...trade.get], [...trade.getPicks]);
  trade.preview = result ? result.data : null;
}

async function loadTradeAssets() {
  trade.assets = null;
  if (!trade.teamId) return;
  const result = await run("trade_assets", trade.teamId);
  if (result) trade.assets = result.data;
}

// ---------------------------------------------------------------------------
// League: stats, history, awards, payroll
// ---------------------------------------------------------------------------

const LEAGUE_TABS = [["players", "All players"], ["leaders", "Stat leaders"], ["teamstats", "Team stats"], ["race", "Award race"], ["payroll", "Payroll"], ["history", "History"], ["awards", "Awards"]];

function renderLeague() {
  const nav = `<div class="subtabs">${LEAGUE_TABS.map(([id, label]) => `<button class="subtab ${leagueTab === id ? "active" : ""}" data-action="league-tab" data-tab="${id}">${label}</button>`).join("")}</div>`;
  const d = cache.league;
  if (!d) return nav + `<p class="muted">Loading...</p>`;
  return nav + { players: leaguePlayers, leaders: leagueLeaders, teamstats: leagueTeamStats, race: leagueRace, payroll: leaguePayroll, history: leagueHistory, awards: leagueAwards }[leagueTab](d);
}

function leaguePlayers(d) {
  const text = playerFilter.text.trim().toLowerCase();
  const rows = d.players.filter((p) => (!playerFilter.team || p.team === playerFilter.team) && (!playerFilter.position || p.position.split("/").includes(playerFilter.position))
    && (playerFilter.free === "all" || (playerFilter.free === "free") === (p.team_id === null)) && (!text || p.name.toLowerCase().includes(text)));
  const sorted = sortRows(rows);
  const shown = sorted.slice(0, 150);
  const opt = (value, label, current) => `<option value="${esc(value)}" ${current === value ? "selected" : ""}>${esc(label)}</option>`;
  const teams = [opt("", "All teams", playerFilter.team)].concat(d.teams.map((t) => opt(t, t, playerFilter.team))).join("");
  const positions = ["", "PG", "SG", "SF", "PF", "C"].map((x) => opt(x, x || "All positions", playerFilter.position)).join("");
  const free = [["all", "Everyone"], ["teams", "On a team"], ["free", "Free agents"]].map(([v, l]) => opt(v, l, playerFilter.free)).join("");
  return `<div class="toolbar"><label>Team <select data-change="pl-team">${teams}</select></label>
      <label>Position <select data-change="pl-position">${positions}</select></label>
      <label>Show <select data-change="pl-free">${free}</select></label>
      <label>Name <input type="search" value="${esc(playerFilter.text)}" placeholder="Search" data-change="pl-text"></label>
      <span class="muted small">${rows.length} players${rows.length > shown.length ? ` (top ${shown.length} shown, narrow the list to see the rest)` : ""}. Select a column heading to sort.</span></div>
    ${table([
      { key: "name", label: "Player", value: (p) => p.name },
      { key: "team", label: "Team", value: (p) => p.team },
      { key: "position", label: "Pos", value: (p) => p.position },
      { key: "age", label: "Age", num: true, value: (p) => p.age },
      { key: "ovr", label: "OVR", num: true, value: (p) => p.ovr },
      { key: "pot_rank", label: "Pot", value: (p) => p.potential },
      { key: "archetype", label: "Archetype", value: (p) => p.archetype },
      { key: "salary", label: "Salary", num: true, value: (p) => money(p.salary) },
      { key: "years", label: "Yrs", num: true, value: (p) => p.years },
      { key: "ppg", label: "PPG", num: true, value: (p) => (p.games ? p.ppg.toFixed(1) : "-") },
      { key: "rpg", label: "RPG", num: true, value: (p) => (p.games ? p.rpg.toFixed(1) : "-") },
      { key: "apg", label: "APG", num: true, value: (p) => (p.games ? p.apg.toFixed(1) : "-") },
    ], shown, { sortable: true, rowClass: (p) => (p.user ? "you" : "") })}`;
}

function leagueLeaders(d) {
  const cards = d.categories.map((c) => `<section class="card"><h2>${esc(c.label)} per game</h2>${c.rows.length ? table([
    { label: "#", num: true, value: (r) => r.rank }, { label: "Player", value: (r) => r.name }, { label: "Team", value: (r) => r.team },
    { label: c.field.toUpperCase(), num: true, value: (r) => r.value.toFixed(1) }, { label: "GP", num: true, value: (r) => r.games },
  ], c.rows, { rowClass: (r) => (r.user ? "you" : "") }) : `<p class="muted">No games have been played yet.</p>`}</section>`).join("");
  return `<p class="muted">A player needs a third of the games played so far to qualify.</p><div class="two-col">${cards}</div>`;
}

function leagueTeamStats(d) {
  const teams = cache.teams || [];
  const options = teams.map((t) => `<option value="${t.id}" ${(statsTeam || (teams.find((x) => x.user) || {}).id) === t.id ? "selected" : ""}>${esc(t.name)}${t.user ? " (you)" : ""}</option>`).join("");
  const f = (v, digits = 1) => (v === undefined ? "-" : v.toFixed(digits));
  return `<div class="toolbar"><label>Team <select data-change="stats-team">${options}</select></label></div>
    <section class="card"><h2>${esc(d.team)}: season stats per game</h2>${table([
      { label: "Player", value: (r) => r.name }, { label: "Pos", value: (r) => r.position }, { label: "GP", num: true, value: (r) => r.games },
      { label: "MPG", num: true, value: (r) => f(r.mpg) }, { label: "PPG", num: true, value: (r) => f(r.ppg) }, { label: "RPG", num: true, value: (r) => f(r.rpg) },
      { label: "APG", num: true, value: (r) => f(r.apg) }, { label: "SPG", num: true, value: (r) => f(r.spg) }, { label: "BPG", num: true, value: (r) => f(r.bpg) },
      { label: "TOV", num: true, value: (r) => f(r.tov) }, { label: "FG%", num: true, value: (r) => f(r.fg) }, { label: "3P%", num: true, value: (r) => f(r.tp) }, { label: "FT%", num: true, value: (r) => f(r.ft) },
    ], d.rows)}</section>`;
}

function leagueRace(d) {
  if (!d.races.length) return `<section class="card"><p class="muted">Not enough games have been played yet.</p></section>`;
  return `<div class="two-col">${d.races.map((r) => `<section class="card"><h2>${esc(r.award)} race</h2>${table([
    { label: "#", num: true, value: (x) => x.rank }, { label: "Player", value: (x) => x.name }, { label: "Team", value: (x) => x.team }, { label: "Season", value: (x) => x.line },
  ], r.rows, { rowClass: (x) => (x.user ? "you" : "") })}</section>`).join("")}</div>`;
}

function leaguePayroll(d) {
  const history = d.history.length ? `<section class="card"><h2>Luxury tax history (most recent 15)</h2>${table([
    { label: "Season", value: (x) => x.season }, { label: "Team", value: (x) => x.team }, { label: "Payroll", num: true, value: (x) => money(x.payroll) }, { label: "Tax", num: true, value: (x) => money(x.tax) },
  ], d.history)}</section>` : "";
  return `<p class="muted">Salary cap ${money(d.cap)} · Luxury tax line ${money(d.tax_line)} · Tax rate $${d.tax_rate.toFixed(2)} per $1 over the line.</p>
    <section class="card"><h2>Payrolls</h2>${table([
      { label: "Team", value: (t) => t.team }, { label: "Payroll", num: true, value: (t) => money(t.payroll) }, { label: "Dead cap", num: true, value: (t) => money(t.dead_cap) },
      { label: "Total", num: true, value: (t) => money(t.total) }, { label: "Status", value: (t) => t.status },
      { label: "Tax paid", num: true, value: (t) => (t.tax_paid ? money(t.tax_paid) : "-") },
    ], d.teams, { rowClass: (t) => (t.user ? "you" : "") })}</section>${history}`;
}

function leagueHistory(d) {
  if (!d.seasons.length) return `<section class="card"><p class="muted">No seasons have been completed yet. History fills in as playoffs end.</p></section>`;
  return `<p>${esc(d.team)} championships: <b>${d.titles}</b>. Select a season for its awards, All-League teams and stat leaders.</p>
    <section class="card"><h2>Seasons</h2>${table([
      { label: "Season", html: (r) => `<button class="link" data-action="season" data-index="${r.index}">${esc(r.season)}</button>` },
      { label: "Champion", value: (r) => r.champion }, { label: "Runner-up", value: (r) => `${r.runner_up} (${r.finals})` },
      { label: "Best record", value: (r) => `${r.best_record[0]} (${r.best_record[1]})` }, { label: "MVP", value: (r) => r.mvp || "-" }, { label: "Finals MVP", value: (r) => r.finals_mvp || "-" },
      { label: "Your team", value: (r) => (r.yours ? `${r.yours.record}, ${r.yours.result}` : "-") },
    ], d.seasons.slice().reverse())}</section>`;
}

function awardLine(e) {
  return `${esc(e.name)} <span class="muted">(${esc(e.team)}, ${esc(e.pos)}, OVR ${e.ovr}) · ${esc(e.line)}</span>`;
}

function leagueAwards(d) {
  const any = Object.values(d.winners).some((list) => list.length);
  if (!any) return `<section class="card"><p class="muted">No awards have been given yet. They are handed out when the playoffs end.</p></section>`;
  const cards = d.names.map((name) => `<section class="card"><h2>${esc(name)}</h2>${d.winners[name].length ? table([
    { label: "Season", value: (w) => w.season }, { label: "Winner", html: (w) => awardLine(w) },
  ], d.winners[name].slice().reverse(), { wrap: true }) : `<p class="muted">None yet.</p>`}</section>`).join("");
  const most = `<section class="card"><h2>Most awards (all-time)</h2>${table([
    { label: "#", num: true, value: (m) => m.rank }, { label: "Player", value: (m) => m.name }, { label: "Awards", num: true, value: (m) => m.total }, { label: "Detail", value: (m) => m.detail },
  ], d.most.map((m, i) => ({ ...m, rank: i + 1 })), { wrap: true })}</section>`;
  return `${most}<div class="two-col">${cards}</div>`;
}

function renderSeasonDetail(d) {
  const r = d.record;
  const awardsHtml = d.award_names.filter((n) => r.awards[n]).map((n) => `<li><b>${esc(n)}:</b> ${awardLine(r.awards[n])}</li>`).join("");
  const teams = r.all_league.map((list, i) => `<h3>${esc(d.all_league_names[i])}</h3><ul class="plain">${list.map((e) => `<li>${awardLine(e)}</li>`).join("")}</ul>`).join("");
  const leaders = Object.entries(r.leaders).map(([label, e]) => `<li><b>${esc(label)}:</b> ${esc(e.name)} <span class="muted">(${esc(e.team)})</span> ${e.value}</li>`).join("");
  return renderDialog(`${r.season} season`, `<p><b>${esc(r.champion)}</b> beat ${esc(r.runner_up)} ${esc(r.finals)}. Best record: ${esc(r.best_record[0])} (${esc(r.best_record[1])}).</p>
    <h3>Awards</h3><ul class="plain">${awardsHtml}</ul>${teams}<h3>Stat leaders (per game)</h3><ul class="plain">${leaders}</ul>`, true);
}

async function loadLeague() {
  const call = { players: ["league_players"], leaders: ["leaders"], teamstats: ["team_stats", statsTeam], race: ["award_race"], payroll: ["payroll"], history: ["history"], awards: ["awards"] }[leagueTab];
  const [result, teams] = await Promise.all([run(...call), leagueTab === "teamstats" ? run("teams") : Promise.resolve(null)]);
  if (result) cache.league = result.data;
  if (teams) cache.teams = teams.data;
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
    const [teams, roster, depth] = await Promise.all([run("teams"), run("roster", rosterTeam), rosterMode === "depth" ? run("depth_chart", rosterTeam) : Promise.resolve(null)]);
    if (teams && roster) { cache.teams = teams.data; cache.roster = roster.data; }
    if (depth) cache.depth = depth.data;
  } else if (view === "standings") {
    const result = await run("standings");
    if (result) cache.standings = result.data;
  } else if (view === "trades") {
    await loadTrades();
  } else if (view === "league") {
    await loadLeague();
  } else if (view === "phase") {
    await loadPhase();
  } else if (view === "saves") {
    saves = await store.list();
  }
  render(true);
}

async function loadTrades() {
  if (!game.trading_open) return;
  const teams = await run("teams");
  if (teams) cache.teams = teams.data;
  if (tradeTab === "propose") {
    if (trade.teamId && !trade.assets) { await loadTradeAssets(); await reloadPreview(); }
  } else if (tradeTab === "offers") {
    const result = await run("offers");
    if (result) cache.offers = result.data;
  } else if (tradeTab === "picks") {
    const result = await run("picks", picksTeam);
    if (result) cache.picks = result.data;
  } else if (tradeTab === "log") {
    const result = await run("trade_log");
    if (result) cache.log = result.data;
  }
}

function resetTrade(keepTeam = false) {
  trade = { teamId: keepTeam ? trade.teamId : "", assets: null, give: new Set(), get: new Set(), givePicks: new Set(), getPicks: new Set(), preview: null };
}

async function afterTrade() {
  // rosters changed: reload everything that shows them
  cache = {};
  await refreshGame();
  await loadView();
}

async function loadPhase() {
  if (game.phase === "Playoffs") {
    const result = await run("playoffs");
    if (result) cache.playoffs = result.data;
  } else if (game.phase === "Draft") {
    const [draftResult, contractResult] = await Promise.all([run("draft_status"), run("contracts")]);
    if (draftResult && contractResult) { cache.draft = draftResult.data; cache.contracts = contractResult.data; }
  } else if (game.phase === "Free Agency") {
    const result = await run("free_agents");
    if (result) cache.fa = result.data;
  }
}

/** Takes a new game state from the engine, refreshes the screen, and autosaves when a new season has begun. */
async function applyState(state, log = []) {
  const season = game.season;
  const phase = game.phase;
  game = state;
  simLog = log;
  cache = {};
  resetTrade();
  if (game.phase === "Playoffs" && phase !== "Playoffs") view = "phase";   // the bracket opens when the playoffs begin
  if (view === "phase" && !PHASE_TABS[game.phase]) view = "dashboard";
  if (view === "trades" && !game.trading_open) view = "dashboard";
  render();
  await loadView();
  if (game.season !== season) await autosave();
  else queueAutosave();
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

/** Saves the game under the name "Autosave". Quiet if the game can't be saved right now (a draft in progress): it tries again after the next change. */
async function autosave() {
  clearTimeout(autosaveTimer);
  if (screen !== "game") return;
  try {
    const result = await engine.call("export_save");
    if (!result.ok) return;
    await store.put({ name: AUTOSAVE, savedAt: new Date().toISOString(), summary: result.data.summary, data: result.data.data });
    autosaveText = `Autosaved ${new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`;
  } catch (error) {
    autosaveText = "Autosave failed";
  }
  const el = document.querySelector(".autosave");
  if (el) el.textContent = autosaveText ? ` · ${autosaveText}` : "";
}

/** Autosaves a moment after the last change, so a burst of clicks makes one save. */
function queueAutosave() {
  clearTimeout(autosaveTimer);
  autosaveTimer = setTimeout(autosave, 1200);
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

/** Reloads the header state after something changed your roster or payroll. */
async function refreshGame() {
  const result = await run("state");
  if (result) { game = result.data; queueAutosave(); }
}

async function trySign(id, offer) {
  const result = await run("sign_free_agent", id, offer);
  if (!result) return;
  const r = result.data;
  if (r.signed) {
    toast(r.message);
    await refreshGame();
    const list = await run("free_agents");
    if (list) cache.fa = list.data;
    render(true);
    return;
  }
  const higher = r.would_sign_for && r.affordable
    ? `<p>He would sign for ${money(r.would_sign_for)} a year.</p><div class="sim-buttons"><button class="primary" data-action="sign-higher" data-id="${id}" data-salary="${r.would_sign_for}">Offer ${money(r.would_sign_for)}</button><button class="ghost" data-action="close-modal">Cancel</button></div>`
    : r.would_sign_for ? `<p>He would sign for ${money(r.would_sign_for)} a year, but you can't fit that. ${esc(r.why)}</p>` : `<p>No offer would change his mind.</p>`;
  modal = renderDialog("He said no", `<p>${esc(r.reason)}</p>${r.motivation ? `<p class="muted">He ${esc(r.motivation)}.</p>` : ""}${r.motivation ? higher : ""}`);
  render(true);
}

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
    if (screen === "game" && !(await ask("Unsaved progress since your last save is lost.", { title: "Go back to the main menu?", ok: "Main menu" }))) return;
    screen = "start";
    saves = await store.list();
    render();
  },
  async view(el) {
    view = el.dataset.view;
    render();
    await loadView();
  },
  async "roster-mode"(el) { rosterMode = el.dataset.mode; cache.depth = null; render(true); await loadView(); },
  sort(el) {
    const key = el.dataset.key;
    sort = { key, dir: sort.key === key ? -sort.dir : (["name", "position", "archetype", "team"].includes(key) ? 1 : -1) };
    render(true);
  },
  async sim(el) {
    let mode = el.dataset.mode;
    if (["game", "week", "month"].includes(mode) && game.phase === "Regular Season") {
      // a sim that would pass the trade deadline is stopped here, so the deadline can't be missed by accident
      const check = await run("sim_check", mode);
      if (!check) return;
      if (check.data.crosses) {
        const d = check.data;
        const answer = d.last_day
          ? await ask(`Today is the last day to make trades. Simulating now passes the trade deadline (${d.deadline}), and trading stays closed until the next draft.`, { title: "Pass the trade deadline?", ok: "Sim past the deadline", danger: true })
          : await ask(`This simulation would pass the trade deadline (${d.deadline}), and trading stays closed until the next draft. You can stop on the last day before it to finish your trades and roster moves.`, { title: "This sim passes the trade deadline", ok: "Sim to the last day before it", alt: "Sim past the deadline" });
        if (answer === false) return;
        if (answer === true && !d.last_day) mode = "deadline";
      }
    }
    if (mode === "season" && !(await ask("The game plays every remaining regular season game.", { title: "Simulate the rest of the season?", ok: "Simulate" }))) return;
    const result = await working("Simulating...", () => run("sim", mode));
    if (result) await applyState(result.data, result.log);
  },
  async "quick-offseason"() {
    if (!(await ask("The playoffs are simulated, the draft is auto-picked, your players are re-signed if they are willing, your roster is filled and free agency runs to the end.", { title: "Skip the rest of the offseason?", ok: "Skip it" }))) return;
    const result = await working("Running the playoffs, draft and free agency...", () => run("quick_offseason"));
    if (!result) return;
    const champion = result.data.champions.length ? `Last champion: ${result.data.champions[result.data.champions.length - 1]}` : "";
    await applyState(result.data, [`The ${result.data.season_label} season is about to begin.`, champion].filter(Boolean));
  },
  async "sim-playoffs"(el) {
    const result = await working("Playing games...", () => run("sim_playoffs", el.dataset.mode));
    if (result) await applyState(result.data, result.log);
  },
  async "finish-playoffs"() {
    const result = await working("Moving on to the draft...", () => run("finish_playoffs"));
    if (result) await applyState(result.data);
  },
  async "draft-start"() {
    const result = await working("Running the lottery and the early picks...", () => run("draft_start"));
    if (result) { await refreshGame(); cache.draft = result.data; render(); }
  },
  async "draft-pick"(el) {
    const result = await working("Drafting...", () => run("draft_pick", el.dataset.id, draftFilter.sign));
    if (result) { await refreshGame(); cache.draft = result.data; render(true); }
  },
  async "draft-auto"() {
    const result = await working("Drafting...", () => run("draft_auto"));
    if (result) { await refreshGame(); cache.draft = result.data; render(true); }
  },
  async "draft-pass"() {
    const result = await working("Passing...", () => run("draft_pass"));
    if (result) { await refreshGame(); cache.draft = result.data; render(true); }
  },
  async release(el) {
    if (!(await ask("His salary stays on your cap as dead money.", { title: `Release ${el.dataset.name}?`, ok: "Release", danger: true }))) return;
    const result = await run("release_player", el.dataset.id);
    if (!result) return;
    game = result.data;
    await loadView();
  },
  async "contract-ask"(el) {
    const result = await run("contract_ask", el.dataset.id);
    if (!result) return;
    toast(result.data.salary ? `He would re-sign for ${money(result.data.salary)} a year.` : "Nothing you can offer will keep him. He is leaving either way.");
  },
  async "contract-release"(el) {
    if (!(await ask("He leaves your team and joins the free agent pool.", { title: "Let him go to free agency?", ok: "Let him go", danger: true }))) return;
    const result = await run("contract_release", el.dataset.id);
    if (result) { cache.contracts = result.data; await refreshGame(); render(true); }
  },
  async "open-fa"() {
    const result = await working("Opening free agency...", () => run("open_free_agency"));
    if (result) await applyState(result.data);
  },
  async sign(el) {
    await trySign(el.dataset.id, null);
  },
  async "sign-higher"(el) {
    modal = "";
    await trySign(el.dataset.id, Number(el.dataset.salary));
  },
  async "fa-advance"(el) {
    const days = Number(el.dataset.days);
    if (days === 0 && !(await ask("You won't be able to sign anyone else this period.", { title: "Skip to the end of free agency?", ok: "Skip ahead" }))) return;
    const result = await working("Running free agency...", () => run("fa_advance", days));
    if (!result) return;
    if (result.data.notice) toast(result.data.notice);
    await applyState(result.data, result.log);
  },
  async "league-tab"(el) { leagueTab = el.dataset.tab; cache.league = null; render(true); await loadView(); },
  async season(el) {
    const result = await run("season_detail", Number(el.dataset.index));
    if (result) { modal = renderSeasonDetail(result.data); render(true); }
  },
  async series(el) {
    const round = Number(el.dataset.round), index = Number(el.dataset.index);
    const result = await run("series_games", round, index);
    if (!result) return;
    const d = result.data;
    lastSeries = { round, index, html: "" };
    const games = d.games.length ? table([
      { label: "Game", num: true, value: (g) => g.n }, { label: "Away", value: (g) => g.away }, { label: "Home", value: (g) => g.home },
      { label: "Result", html: (g) => `<button class="link" data-action="series-box" data-round="${round}" data-index="${index}" data-game="${g.n}">${esc(g.winner)} win ${esc(g.score)}</button>` },
    ], d.games) : `<p class="muted">No games played yet.</p>`;
    lastSeries.html = renderDialog(`${d.team1} vs ${d.team2}`, `<p class="muted">${esc(d.round)} · ${esc(d.status)}</p>${games}`);
    modal = lastSeries.html;
    render(true);
  },
  async "series-box"(el) {
    const result = await run("series_box", Number(el.dataset.round), Number(el.dataset.index), Number(el.dataset.game));
    if (result) { modal = renderBox(result.data); render(true); }
  },
  "back-to-series"() { modal = lastSeries ? lastSeries.html : ""; render(true); },
  "open-offers"() { tradeTab = "offers"; return actions.view({ dataset: { view: "trades" } }); },
  async "trade-tab"(el) { tradeTab = el.dataset.tab; cache.offers = cache.log = cache.picks = null; render(true); await loadView(); },
  "trade-clear"() { resetTrade(true); reloadPreview().then(() => render(true)); },
  async "trade-submit"() {
    const result = await working("Waiting for an answer...", () => run("trade_submit", trade.teamId, [...trade.give], [...trade.givePicks], [...trade.get], [...trade.getPicks]));
    if (!result) return;
    const r = result.data;
    modal = renderDialog(r.accepted ? "Trade completed" : "Trade refused", `<p>${esc(r.message)}</p>`);
    if (r.accepted) { resetTrade(true); await afterTrade(); } else render(true);
  },
  async "offer-accept"(el) {
    const result = await run("offer_respond", Number(el.dataset.index), true);
    if (!result) return;
    modal = renderDialog(result.data.completed ? "Trade completed" : "Trade not completed", `<p>${esc(result.data.message)}</p>`);
    await afterTrade();
  },
  async "offer-decline"(el) {
    const result = await run("offer_respond", Number(el.dataset.index), false);
    if (!result) return;
    cache.offers = null;
    await refreshGame();
    await loadView();
  },
  async box(el) {
    lastSeries = null;
    const result = await run("box_score", Number(el.dataset.index));
    if (result) { modal = renderBox(result.data); render(true); }
  },
  "answer-yes"() { answer(true); },
  "answer-no"() { answer(false); },
  "answer-alt"() { answer("alt"); },
  "close-modal"(el, event) {
    if (event && event.target.closest("[data-stop]") && !event.target.closest("[data-action='close-modal']")) return;
    modal = "";
    lastSeries = null;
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
    if (!(await ask("This can't be undone.", { title: `Delete the save "${el.dataset.name}"?`, ok: "Delete", danger: true }))) return;
    await store.remove(el.dataset.name);
    saves = await store.list();
    render(true);
  },
};

const changes = {
  async "stats-team"(el) { statsTeam = el.value; cache.league = null; await loadView(); },
  async "trade-team"(el) {
    resetTrade();
    trade.teamId = el.value;
    await working("Loading rosters...", async () => { await loadTradeAssets(); await reloadPreview(); });
  },
  async "trade-toggle"(el) {
    const sets = { give: [trade.give, trade.givePicks], get: [trade.get, trade.getPicks] }[el.dataset.side];
    const set = sets[el.dataset.kind === "pick" ? 1 : 0];
    el.checked ? set.add(el.dataset.id) : set.delete(el.dataset.id);
    await reloadPreview();
    render(true);
  },
  async "picks-team"(el) { picksTeam = el.value; cache.picks = null; await loadView(); },
  "draft-position"(el) { draftFilter.position = el.value; render(true); },
  "draft-sign"(el) { draftFilter.sign = el.checked; },
  "fa-position"(el) { faFilter.position = el.value; render(true); },
  "fa-text"(el) { faFilter.text = el.value; render(true); },
  async "stop-offers"(el) {
    settings.stopOnOffers = el.checked;
    saveSettings();
    render(true);
    await run("set_stop_on_offers", settings.stopOnOffers);
  },
  "fa-fits"(el) { faFilter.fits = el.checked; render(true); },
  "pl-text"(el) { playerFilter.text = el.value; render(true); },
  "pl-team"(el) { playerFilter.team = el.value; render(true); },
  "pl-position"(el) { playerFilter.position = el.value; render(true); },
  "pl-free"(el) { playerFilter.free = el.value; render(true); },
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
  async "contract-offer"(form) {
    const data = new FormData(form);
    const result = await run("contract_offer", form.dataset.id, Math.round(Number(data.get("salary")) * 1_000_000), Number(data.get("years")));
    if (!result) return;
    if (result.data.signed) {
      toast(result.data.message);
      const list = await run("contracts");
      if (list) cache.contracts = list.data;
      await refreshGame();
      render(true);
    } else {
      toast(`He turned it down. ${result.data.reason}`);
    }
  },
  async "save-slot"(form) {
    const name = new FormData(form).get("name").trim();
    if (!name) return;
    const existing = saves.some((s) => s.name === name);
    if (existing && !(await ask("The old save with this name is overwritten.", { title: `Replace the save "${name}"?`, ok: "Replace", danger: true }))) return;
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
  if (event.key === "Escape" && question) { answer(false); return; }
  if (event.key === "Escape" && modal) { modal = ""; lastSeries = null; render(true); }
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
  if (!settings.stopOnOffers) await run("set_stop_on_offers", false);
  saves = await store.list();
  screen = "start";
  render();
  window.rowe = { engine };   // handy in the browser console
}

boot();
