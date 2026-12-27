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
let draftFilter = { position: "", sign: true };
let faFilter = { position: "", fits: false, text: "" };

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

const PHASE_TABS = { "Playoffs": "Playoffs", "Draft": "Draft and Contracts", "Free Agency": "Free Agency" };

function tabList() {
  const tabs = [["dashboard", "Dashboard"]];
  if (PHASE_TABS[game.phase]) tabs.push(["phase", PHASE_TABS[game.phase]]);
  return tabs.concat([["roster", "Roster"], ["standings", "Standings"], ["schedule", "Schedule"], ["saves", "Saves"]]);
}

function renderGame() {
  const tabs = tabList().map(([id, label]) => `<button class="tab ${view === id ? "active" : ""}" data-action="view" data-view="${id}">${label}</button>`).join("");
  return `<header class="topbar">
      <div><span class="team-name">${esc(game.team.name)}</span> <span class="record">${game.team.wins}-${game.team.losses}</span></div>
      <div class="meta">${esc(game.date)} · ${esc(game.phase)} · ${esc(game.difficulty)}</div>
      <button class="ghost" data-action="home">Menu</button>
    </header>
    <nav class="tabs" aria-label="Sections">${tabs}</nav>
    <main class="page">${{ dashboard: renderDashboard, phase: renderPhase, roster: renderRoster, standings: renderStandings, schedule: renderSchedule, saves: renderSaves }[view]()}</main>`;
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
  const banners = game.banners.map((b) => `<div class="banner">${esc(b)}</div>`).join("");
  const sim = cache.schedule || { played: [], upcoming: [] };
  const play = game.can_sim ? `<div class="sim-buttons">
        <button class="primary" data-action="sim" data-mode="game">Sim to your next game</button>
        <button data-action="sim" data-mode="week">Sim 1 week</button>
        <button data-action="sim" data-mode="month">Sim 30 days</button>
        ${game.can_sim_to_deadline ? `<button data-action="sim" data-mode="deadline">Sim to the trade deadline</button>` : ""}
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
  const status = data.complete
    ? `<p class="banner">${esc(data.champion)} are the champions.${data.user_champion ? " That's your team." : ""}</p>`
    : `<p>${esc(data.current_round)}. ${data.in_playoffs ? `Your series: ${esc(data.your_series)}.` : "Your team isn't in the playoffs right now."}</p>`;
  const seeds = ["Eastern", "Western"].map((conf) => `<section><h3>${conf} seeds</h3>${table([
    { label: "#", num: true, value: (t) => t.seed }, { label: "Team", value: (t) => t.name },
    { label: "W", num: true, value: (t) => t.wins }, { label: "L", num: true, value: (t) => t.losses },
  ], data.seeds[conf], { rowClass: (t) => (t.user ? "you" : "") })}</section>`).join("");
  const rounds = data.rounds.slice().reverse().map((r) => `<section class="card"><h2>${esc(r.name)}</h2><div class="series-grid">${r.series.map(seriesCard).join("")}</div></section>`).join("");
  return `<section class="card"><h2>Playoffs</h2>${status}<div class="sim-buttons">${buttons}</div></section>${rounds}
    <section class="card"><h2>Seeds</h2><div class="two-col">${seeds}</div></section>`;
}

function rookieTable(list, buttonLabel) {
  const rows = list.filter((p) => !draftFilter.position || p.position === draftFilter.position);
  return table([
    { label: "Player", value: (p) => p.name }, { label: "Pos", value: (p) => p.position },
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
      ${rookieTable(d.prospects, "Draft")}`;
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
  const key = ["name", "position", "age", "ovr", "potential", "archetype", "salary", "years"].includes(sort.key) ? sort.key : "ovr";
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
      { key: "potential", label: "Pot", value: (p) => p.potential }, { key: "archetype", label: "Archetype", value: (p) => p.archetype },
      { key: "salary", label: "Asking", num: true, value: (p) => money(p.salary) }, { key: "years", label: "Yrs", num: true, value: (p) => p.years },
      { label: "", html: (p) => `<button class="${p.fits ? "primary" : ""}" data-action="sign" data-id="${p.id}">Sign</button>` },
    ], shown, { sortable: true })}`;
}

function renderDialog(title, body) {
  return `<div class="overlay" data-action="close-modal"><div class="dialog narrow-dialog" role="dialog" aria-modal="true" aria-label="${esc(title)}" data-stop>
    <div class="dialog-head"><h2>${esc(title)}</h2><button class="ghost" data-action="close-modal">Close</button></div>${body}</div></div>`;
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
  } else if (view === "phase") {
    await loadPhase();
  } else if (view === "saves") {
    saves = await store.list();
  }
  render(true);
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
  game = state;
  simLog = log;
  cache = {};
  if (view === "phase" && !PHASE_TABS[game.phase]) view = "dashboard";
  render();
  await loadView();
  if (game.season !== season) await autosave();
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

/** Reloads the header state after something changed your roster or payroll. */
async function refreshGame() {
  const result = await run("state");
  if (result) game = result.data;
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
    if (result) await applyState(result.data, result.log);
  },
  async "quick-offseason"() {
    if (!confirm("Let the game play the rest of the offseason for you? The playoffs are simulated, the draft is auto-picked, your players are re-signed if they are willing, your roster is filled and free agency runs to the end.")) return;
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
    if (!confirm(`Release ${el.dataset.name}? His salary stays on your cap as dead money.`)) return;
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
    if (!confirm("Let him go to free agency?")) return;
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
    if (days === 0 && !confirm("Skip to the end of free agency? You won't be able to sign anyone else this period.")) return;
    const result = await working("Running free agency...", () => run("fa_advance", days));
    if (!result) return;
    if (result.data.notice) toast(result.data.notice);
    await applyState(result.data, result.log);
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
  "draft-position"(el) { draftFilter.position = el.value; render(true); },
  "draft-sign"(el) { draftFilter.sign = el.checked; },
  "fa-position"(el) { faFilter.position = el.value; render(true); },
  "fa-text"(el) { faFilter.text = el.value; render(true); },
  "fa-fits"(el) { faFilter.fits = el.checked; render(true); },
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
