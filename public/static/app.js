// Participant interface of the PAQ rating study (ISO/TS 12913-2, Method A).
// Plain JavaScript, no build step. Talks to api.php.

// Interface texts: static/texts.json (defaults), changed texts come with the configuration (admin area).
let TEXT = { en: {}, de: {} };

const app = document.getElementById("app");
const params = new URLSearchParams(window.location.search);
const S = {
  cfg: null,
  lang: "de",
  pid: null,
  invited: ["online", "in_person"].includes(params.get("invited")) ? params.get("invited") : null,
  code: null,          // group code from the invitation link (?c=...)
  volumeUrl: null,      // random study clip for the volume-setting page
  volumeDone: false,    // true once the participant has completed the volume page
  demographics: null,
  module: "paq",        // the module this link runs (from the configuration)
  mode: "online",       // RGT only: "interviewer" with ?mode=interviewer
  token: null,          // interviewer password (header of every request)
  modules: ["paq"],     // the modules of this link, run one after the other
  impl: { paq: {} },    // per module: afterConsent(), instructions(), next() (a module script, e.g. static/rgt.js, registers itself here)
  hooks: {},            // impl of the current module
  personId: null,       // id of the first session of this person; links the sessions of the modules
  profile: null,        // answers about the person and the listening situation, sent again when the next module starts
  externalId: null,     // the participant's own identifier (only when interface.participant_id is "ask" or "url")
  totalSteps: 0,        // total number of steps across all modules (clips × steps + block modules)
  currentStep: 0,       // current step position (0 to totalSteps-1)
  moduleSteps: {},      // steps per module: { module: { clips: n, stepsPerClip: n } }
};

const ID_PATTERN = /^[A-Za-z0-9._-]{1,40}$/;       // the same rule as in api.php

/** Switch to a module: its steps and its configuration. */
async function useModule(id, fetchConfig = true) {
  if (fetchConfig) S.cfg = await api("config", { query: { ...(S.code ? { c: S.code } : {}), module: id } });
  S.module = id;
  S.hooks = S.impl[id] || {};
  // Initialize progress tracking for this module
  initModuleProgress(S.cfg, id);
}

// ------------------------------------------------------------------ helpers

// A module can replace a text by defining "<module>_<key>" (e.g. rgt_welcome_text replaces welcome_text).
const t = (key, vars = {}) => {
  const keys = S.module === "paq" ? [key] : [`${S.module}_${key}`, key];
  let text = null;
  for (const k of keys) { text = (TEXT[S.lang] || {})[k] ?? TEXT.en[k] ?? null; if (text !== null) break; }
  return (text ?? key).replace(/\{(\w+)\}/g, (_, k) => vars[k] ?? "");
};

const esc = (s) => String(s).replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// Text that follows the language switch: rendered with data-i18n, so relabel() can translate the
// current screen in place without re-rendering it (which would lose audio progress or ticked answers).
const tx = (key, vars = {}) =>
  `<span data-i18n="${key}" data-vars="${esc(JSON.stringify(vars))}">${esc(t(key, vars))}</span>`;

function setText(el, key, vars = {}) {
  el.dataset.i18n = key;
  el.dataset.vars = JSON.stringify(vars);
  el.textContent = t(key, vars);
}

const termOf = (key) => {
  const item = S.cfg.items.find((i) => i.key === key);
  return item ? (item.terms[S.lang] ?? item.terms[S.cfg.default_language] ?? key) : key;
};

function relabel() {
  app.querySelectorAll("[data-i18n]").forEach((el) => {
    el.textContent = t(el.dataset.i18n, JSON.parse(el.dataset.vars || "{}"));
  });
  app.querySelectorAll("[data-term]").forEach((el) => { el.textContent = termOf(el.dataset.term); });
  const prog = document.getElementById("progress");
  if (prog.dataset.i18n) prog.textContent = t(prog.dataset.i18n, JSON.parse(prog.dataset.vars || "{}"));
}

const store = {
  get(k) { try { return window.localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { window.localStorage.setItem(k, v); } catch { /* ignore */ } },
  del(k) { try { window.localStorage.removeItem(k); } catch { /* ignore */ } },
};

async function api(route, { method = "GET", body, query = {} } = {}) {
  const q = new URLSearchParams({ r: route, ...query });
  const headers = { "Content-Type": "application/json" };
  if (S.token) headers["X-Interviewer-Token"] = S.token;
  const res = await fetch(`api.php?${q}`, {
    method, headers,
    body: body ? JSON.stringify(body) : undefined, cache: "no-store",
  });
  let data = {};
  try { data = await res.json(); } catch { /* empty */ }
  if (!res.ok) {
    const err = new Error(data.detail || `HTTP ${res.status}`);
    err.status = res.status;
    throw err;
  }
  return data;
}

function render(html) {
  app.innerHTML = html;
  window.scrollTo(0, 0);
  const h = app.querySelector("h1");
  if (h) { h.tabIndex = -1; h.focus({ preventScroll: true }); }
}

function showError(e) {
  console.error(e);
  render(`<div class="panel"><h1>${tx("title")}</h1><p class="note">${tx("error")}</p>
    <p class="muted">${esc(e.message || "")}</p></div>`);
}

function setProgress(key, vars = {}, progressData = null) {
  const el = document.getElementById("progress");
  if (!key) { delete el.dataset.i18n; el.textContent = ""; el.dataset.progress = "0"; return; }
  setText(el, key, vars);
  // Update full-width progress bar if data provided
  if (progressData) {
    const { current, total } = progressData;
    const pct = total > 0 ? Math.min(100, Math.max(0, (current / total) * 100)) : 0;
    el.dataset.progress = pct;
    // Show percentage as number in the progress text
    el.textContent = Math.round(pct) + "%";
    // Update the full-width progress bar below header
    const fullBar = document.getElementById("progress-bar-full");
    if (fullBar) {
      fullBar.style.width = pct.toFixed(1) + "%";
    }
  }
}

/** Calculate total steps across all modules.
 *  Progress advances per CLIP (soundscape), not per individual rating within a clip.
 *  Total = PAQ clips + block modules
 *  Block modules don't have clip steps - they're counted as 1 step each.
 */
function calculateTotalSteps(cfg) {
  const runModules = cfg.modules || ["paq"];
  let total = 0;
  
  for (let i = 0; i < runModules.length; i++) {
    const mod = runModules[i];
    if (mod === "paq" || (cfg.module_kinds && cfg.module_kinds[mod] === "survey")) {
      const clipsPerParticipant = cfg.stimuli?.clips_per_participant || 0;
      const clips = clipsPerParticipant > 0 ? clipsPerParticipant : 10;
      total += clips;
    } else {
      total += 1;
    }
  }
  
  return total;
}

/** Get the number of clip steps for a module (PAQ has multiple steps, block modules have 1). */
function getClipStepsCount(cfg, module) {
  if (module === "paq") {
    // PAQ has clip steps (interview, prss, ros, etc.)
    // These are defined by other modules with kind="clip_step"
    const runModules = cfg.modules || [];
    // Count PAQ + any clip steps (interview, prss, ros, etc.)
    // Clip steps are modules with kind="clip_step" or just other enabled modules that add steps
    let clipSteps = 1;  // PAQ itself counts as 1 step
    for (const mod of runModules) {
      if (mod !== "paq") {
        // These are clip steps like interview, prss, ros, etc.
        // They are defined in their module manifests
        clipSteps += 1;
      }
    }
    return clipSteps;
  }
  // Block modules have 1 step
  return 1;
}

/** Initialize progress tracking when a module starts. */
function initModuleProgress(cfg, module) {
  // Calculate total steps for all modules (clips, not individual ratings)
  S.totalSteps = calculateTotalSteps(cfg);
  
  // Get clip steps for current module (still needed for internal tracking)
  S.clipSteps = getClipStepsCount(cfg, module);
  
  // Calculate completed steps from previous modules
  const runModules = cfg.modules || ["paq"];
  let completed = 0;
  
  for (const mod of runModules) {
    if (mod === module) break;
    if (mod === "paq") {
      const clipsPerParticipant = cfg.stimuli?.clips_per_participant || 0;
      const clips = clipsPerParticipant > 0 ? clipsPerParticipant : 10;
      completed += clips;  // count clips, not clip × steps
    } else {
      completed += 1;
    }
  }
  
  S.completedBeforeCurrent = completed;
  S.currentStep = completed;
  
  // Initial progress bar update - show starting progress (may be > 0 if not first module)
  // Use a small minimum progress to ensure the bar is visible even at start
  const startPct = S.totalSteps > 0 ? Math.max(2, (completed / S.totalSteps) * 100) : 0;
  const progressEl = document.getElementById("progress");
  if (progressEl) {
    progressEl.dataset.progress = startPct.toFixed(1);
  }
  // Update the full-width progress bar below header
  const fullBar = document.getElementById("progress-bar-full");
  if (fullBar) {
    fullBar.style.width = Math.max(2, startPct).toFixed(1) + "%";
  }
}

/** Update progress when a clip is completed. */
function updateClipProgress(nDone, nTotal) {
  // nDone: 0-indexed clip number in current module (0 = first clip just completed)
  // nTotal: total clips in current module
  
  // Progress advances per CLIP (soundscape), not per individual rating
  // After completing clip 0 (first clip), we're at 1/nTotal progress
  S.currentStep = S.completedBeforeCurrent + (nDone + 1);
  
  // Update progress bar
  setProgress("rate_label", { n: nDone + 1, total: nTotal }, {
    current: S.currentStep,
    total: S.totalSteps
  });
}

/** Update progress when moving to the next module (block module). */
function updateModuleProgress(currentModuleIndex, totalModules) {
  // Each block module counts as 1 step
  S.currentStep = currentModuleIndex + 1;  // +1 because we're starting the current module
  
  // Update progress bar
  setProgress("part_title", { n: currentModuleIndex + 1, total: totalModules }, {
    current: S.currentStep,
    total: S.totalSteps
  });
}

const LANG_NAMES = { de: "Deutsch", en: "English" };

/** Order: ?lang= in the link, earlier choice in this browser, browser language, configured default. */
function initialLanguage() {
  const ok = (l) => l && S.cfg.languages.includes(l);
  const url = params.get("lang");
  if (ok(url)) return url;
  const saved = store.get("paq_lang");
  if (ok(saved)) return saved;
  for (const l of navigator.languages || [navigator.language || ""]) {
    const short = l.slice(0, 2).toLowerCase();
    if (ok(short)) return short;
  }
  return S.cfg.default_language;
}

function applyLanguage() {
  document.documentElement.lang = S.lang;
  document.title = t("title");
  document.getElementById("brand").textContent = t("title");
  document.querySelectorAll("#lang-switch button").forEach((b) => {
    b.setAttribute("aria-pressed", b.dataset.lang === S.lang ? "true" : "false");
  });
}

/** Switch the language at any point; the current screen is translated in place. */
function switchLanguage(lang) {
  if (lang === S.lang) return;
  S.lang = lang;
  store.set("paq_lang", lang);
  applyLanguage();
  relabel();
  document.querySelectorAll("#credits-body p[data-lang]").forEach((p) => { p.hidden = p.dataset.lang !== S.lang; });
}

function isMobile() {
  const coarse = window.matchMedia && window.matchMedia("(pointer: coarse)").matches;
  return /Mobi|Android|iPhone|iPad/i.test(navigator.userAgent) || (coarse && window.innerWidth < 900);
}

// ------------------------------------------------------------------ start

async function loadTexts(overrides) {
  try {
    const r = await fetch("static/texts.json", { cache: "no-cache" });
    if (r.ok) TEXT = await r.json();
  } catch { /* defaults stay empty; keys are shown */ }
  try {
    const m = await api("texts");
    for (const l of Object.keys(m || {})) TEXT[l] = { ...(TEXT[l] || {}), ...m[l] };
  } catch { /* fall back to static/texts.json */ }
  for (const l of Object.keys(overrides || {})) TEXT[l] = { ...(TEXT[l] || {}), ...overrides[l] };
}

async function init() {
  await loadTexts();
  try {
    // the group code is read first: some settings can differ per group ([group.NAME] in config.ini)
    S.code = params.get("c") || store.get("paq_code");
    if (params.get("c")) store.set("paq_code", params.get("c"));
    S.cfg = await api("config", { query: S.code ? { c: S.code } : {} });
  } catch (e) { return showError(e); }
  S.module = S.cfg.module || "paq";
  S.modules = S.cfg.modules && S.cfg.modules.length ? S.cfg.modules : [S.module];
  S.mode = params.get("mode") === "interviewer" && S.cfg.interviewer_enabled ? "interviewer" : "online";
  if (S.cfg.interface.participant_id === "url") {          // identifier from the link, e.g. ?pid=ABC123
    const fromLink = (params.get(S.cfg.interface.participant_id_param) || "").trim();
    if (ID_PATTERN.test(fromLink)) S.externalId = fromLink;
  }
  try {
    // the steps of the other modules (static/rgt.js or generic static/survey.js); texts keep working through "<module>_<key>"
    let surveyMod = null;
    for (const m of S.modules) {
      if (m === "paq") continue;
      if (S.cfg.module_kinds && S.cfg.module_kinds[m] === "survey") {
        if (!surveyMod) surveyMod = await import("./survey.js");
        surveyMod.registerSurveyModule(m);
      } else {
        await import(`./${m}.js`);
      }
    }
  } catch (e) { return showError(e); }
  S.hooks = S.impl[S.module] || {};
  await loadTexts(S.cfg.texts);
  // Progress tracking is initialized later: in resume check or in showWelcome after consent
  if (S.cfg.test_group) {                   // a tester must not forget that listening is not enforced
    const bar = document.createElement("div");
    bar.className = "testbar";
    bar.textContent = "TEST GROUP – recordings need not be played to the end. Test sessions are left out of the results by default.";
    document.body.prepend(bar);
  }
  installPauseOnLeave();
  S.lang = initialLanguage();
  const sw = document.getElementById("lang-switch");
  sw.innerHTML = S.cfg.languages.map((l) =>
    `<button type="button" data-lang="${l}" lang="${l}">${esc(LANG_NAMES[l] || l.toUpperCase())}</button>`).join("");
  sw.querySelectorAll("button").forEach((b) => { b.onclick = () => switchLanguage(b.dataset.lang); });
  sw.hidden = S.cfg.languages.length < 2;
  applyLanguage();

  if (!S.cfg.module_enabled && !(S.cfg.clip_steps && S.cfg.clip_steps.length)) {
    return render(`<div class="panel"><h1>${tx("module_off_title")}</h1><p>${tx("module_off_text")}</p></div>`);
  }
  if (S.cfg.block_mobile && isMobile() && S.mode !== "interviewer") {
    return render(`<div class="panel"><h1>${tx("mobile_title")}</h1><p>${tx("mobile_text")}</p></div>`);
  }

  const saved = store.get("paq_pid");
  if (saved && S.mode === "online") {
    try {
      const st = await api("state", { query: { pid: saved } });
      // a saved session of another group (e.g. an unfinished test run) must not be continued under this link
      const norm = (c) => String(c || "").replace(/[^A-Za-z0-9]/g, "").toUpperCase();
      if (!st.finished && (!S.code || norm(st.access_code) === norm(S.code))) {
        S.personId = store.get("paq_person");
        try { S.profile = JSON.parse(store.get("paq_profile") || "null"); } catch { S.profile = null; }
        // Progress will be initialized in loadNext() from the actual API response
        const needCode = Boolean(st.access_code && !S.code);
        if (needCode) S.code = st.access_code;
        if (st.legacy_survey) {
          const surveyMod = await import("./survey.js");
          surveyMod.registerSurveyModule(st.module);
          S.cfg = await api("config", { query: { ...(S.code ? { c: S.code } : {}), module: st.module, pid: saved } });
          for (const l of Object.keys(S.cfg.texts || {})) TEXT[l] = { ...(TEXT[l] || {}), ...S.cfg.texts[l] };
          await useModule(st.module, false);
        } else if (needCode || (st.module && st.module !== S.module)) {
          await useModule(st.module || S.module, true);
        }
        return showResume(saved);
      }
    } catch { /* unknown participant: start again */ }
    store.del("paq_pid"); store.del("paq_person"); store.del("paq_profile");
  }
  if ((S.cfg.require_code || S.code) && S.mode === "online") {
    try {
      const a = await api("access", { query: { c: S.code || "" } });
      if (a.status !== "ok") return showInactive(a.status);
    } catch (e) { return showError(e); }
  }
  showWelcome();
}

/** The invitation link cannot be used (missing, wrong, expired or used up), or too many sessions from one IP. */
function showInactive(status) {
  const key = { missing: "code_missing", invalid: "code_invalid", expired: "code_expired",
                used_up: "code_used_up", too_many_sessions: "too_many" }[status] || "code_invalid";
  render(`<div class="panel"><h1>${tx(status === "too_many_sessions" ? "too_many_title" : "inactive_title")}</h1>
    <p>${tx(key)}</p></div>`);
}

// ------------------------------------------------------------------ pause when the page is left

/** Audio elements of the current screen; paused when the participant leaves the page (config [interface]). */
const active = new Set();

function installPauseOnLeave() {
  const pauseAll = () => {
    let paused = false;
    active.forEach((a) => { if (!a.paused) { a.pause(); paused = true; } });
    const note = document.getElementById("leftnote");
    if (paused && note) { setText(note, "paused_left"); note.hidden = false; }
  };
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && S.cfg.interface.pause_when_hidden) pauseAll();
  });
  window.addEventListener("blur", () => { if (S.cfg.interface.pause_on_blur) pauseAll(); });
}

function showResume(pid) {
  render(`<div class="panel"><h1>${tx("resume_title")}</h1><p>${tx("resume_text")}</p>
    <div class="actions"><button class="primary" id="yes">${tx("resume_yes")}</button>
    <button id="no">${tx("resume_no")}</button></div></div>`);
  document.getElementById("yes").onclick = () => {
    S.pid = pid;
    if (S.hooks.afterConsent) S.hooks.afterConsent();
    (S.hooks.next || loadNext)();
  };
  document.getElementById("no").onclick = async () => {
    store.del("paq_pid"); store.del("paq_person"); store.del("paq_profile");
    S.personId = null; S.profile = null;
    if (S.module !== S.modules[0]) await useModule(S.modules[0]);
    showWelcome();
  };
}

export function isSoundwalkMode() {
  return S.cfg && S.cfg.soundwalk_mode === "soundwalk";
}

export function captureGps() {
  let gpsData = null;
  if (isSoundwalkMode() && S.cfg.gps_enabled && typeof navigator !== "undefined" && navigator.geolocation) {
    const minAcc = Number(S.cfg.gps_accuracy_min_m ?? 50);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const acc = pos.coords.accuracy;
        if (minAcc <= 0 || acc <= minAcc) {
          gpsData = {
            latitude: pos.coords.latitude,
            longitude: pos.coords.longitude,
            accuracy_m: acc,
            timestamp: new Date(pos.timestamp || Date.now()).toISOString(),
          };
        }
      },
      () => {},
      { enableHighAccuracy: true, timeout: 5000, maximumAge: 30000 }
    );
  }
  return { get: () => gpsData };
}

function showWelcome() {
  const iv = S.mode === "interviewer" ? `
    <h2>${tx("interviewer_title")}</h2><p class="muted">${tx("interviewer_text")}</p>
    <label class="block" for="pw">${tx("interviewer_password")}</label>
    <input type="password" id="pw" autocomplete="off">` : "";
  render(`<div class="panel"><h1>${tx("welcome_title")}</h1>
    <p>${tx("welcome_text")}</p><p>${tx("consent_text")}</p>
    ${isSoundwalkMode() && S.cfg.gps_enabled ? `<p class="muted" id="gps-consent">${tx("soundwalk_gps_consent")}</p>` : ""}
    ${S.externalId && S.mode === "online" ? `<p class="muted">${tx("id_from_link", { id: S.externalId })}</p>` : ""}
    <label class="check"><input type="checkbox" id="consent"> <span>${tx("consent_check")}</span></label>
    ${iv}
    <div class="actions"><button class="primary" id="go" disabled>${tx("start")}</button></div></div>`);
  const consent = document.getElementById("consent");
  const go = document.getElementById("go");
  consent.onchange = () => { go.disabled = !consent.checked; };
  go.onclick = async () => {
    if (S.mode === "interviewer") {
      S.token = document.getElementById("pw").value.trim();
      if (!S.token) return;
      go.disabled = true;
      try {
        const ok = (await api("interviewer_check", { query: { c: S.code || "" } })).ok;      // before anything is asked
        if (!ok) { S.token = null; return showWrongPassword(); }
      } catch (e) { return showError(e); }
    }
    if (S.hooks.afterConsent) S.hooks.afterConsent();
    if (S.mode === "online" && S.cfg.interface.participant_id !== "off" && !S.externalId) showIdentifier(); else afterIdentifier();
  };
}

const afterIdentifier = () => (S.cfg.interface.demographics ? showDemographics() : showAbout());

const REQ = '<span class="req" aria-hidden="true">*</span>';
const reqLegend = () => `<p class="muted req-legend">${tx("required_legend")}</p>`;

// ------------------------------------------------------------------ participant identifier (optional, off by default)

/** The participant types the identifier they were given (interface.participant_id = "ask", or "url" without a valid link parameter). */
function showIdentifier(problem = false) {
  render(`<div class="panel"><h1>${tx("id_title")}</h1><p>${tx("id_text")}</p>${reqLegend()}
    <label class="block" for="ext_id">${tx("id_label")}${REQ}</label>
    <input type="text" id="ext_id" maxlength="40" autocomplete="off" autocapitalize="off" spellcheck="false" aria-required="true">
    <p class="note" id="msg" ${problem ? "" : "hidden"}>${tx("id_invalid")}</p>
    <div class="actions"><button class="primary" id="go">${tx("next")}</button></div></div>`);
  const input = document.getElementById("ext_id");
  const go = () => {
    const v = input.value.trim();
    if (!ID_PATTERN.test(v)) { document.getElementById("msg").hidden = false; input.focus(); return; }
    S.externalId = v;
    afterIdentifier();
  };
  document.getElementById("go").onclick = go;
  input.onkeydown = (e) => { if (e.key === "Enter") go(); };
  input.focus();
}

// ------------------------------------------------------------------ demographics (sent with the session)

const DEMO = {
  age_group: ["18-24", "25-34", "35-44", "45-54", "55-64", "65+", "na"],
  gender: ["female", "male", "diverse", "na"],
  first_language: ["de", "en", "other", "na"],
  sound_expertise: ["none", "hobby", "professional", "na"],
  residence: ["city", "town", "rural", "na"],
};

// ISO/TS 12913-2 Annex A.2 classification. Required on the page while interface.annex_a2_required is true (default);
// when it is false, an unanswered question is sent as "" and stored as NULL. The server never requires them.
const DEMO_OPTIONAL = {
  site_relation: ["resident", "visitor", "na"],
  participant_type: ["lay", "expert", "na"],
};

function showDemographics() {
  const annexRequired = S.cfg.interface.annex_a2_required !== false;   // default true
  const group = (field) => {
    const opts = DEMO[field] || DEMO_OPTIONAL[field];
    const req = Object.prototype.hasOwnProperty.call(DEMO, field) || annexRequired;
    return `<label class="block">${tx(`demo_${field}_q`)}${req ? REQ : ""}</label>
    <div class="radios"${req ? ' role="radiogroup" aria-required="true"' : ""}>${opts.map((v) =>
      `<label><input type="radio" name="${field}" value="${v}"> ${tx(`demo_${field}_${v}`)}</label>`).join("")}</div>`;
  };
  render(`<div class="panel"><h1>${tx("demo_title")}</h1><p>${tx("demo_text")}</p>${reqLegend()}
    ${[...Object.keys(DEMO), ...Object.keys(DEMO_OPTIONAL)].map(group).join("")}
    <input type="text" id="lang_other" maxlength="100" autocomplete="off" hidden>
    <p class="note" id="msg" hidden></p>
    <div class="actions"><button class="primary" id="go">${tx("next")}</button></div></div>`);
  const other = document.getElementById("lang_other");
  app.querySelector("input[name=first_language][value=other]").closest(".radios").after(other);
  app.querySelectorAll("input[name=first_language]").forEach((r) => {
    r.onchange = () => { other.hidden = r.value !== "other" || !r.checked; if (!other.hidden) other.focus(); };
  });
  document.getElementById("go").onclick = () => {
    const d = {};
    for (const f of Object.keys(DEMO)) {
      const c = app.querySelector(`input[name=${f}]:checked`);
      if (!c) { const m = document.getElementById("msg"); setText(m, "demo_missing"); m.hidden = false; return; }
      d[f] = c.value;
    }
    d.first_language_other = d.first_language === "other" ? other.value.trim() : "";
    const required = S.cfg.interface.annex_a2_required !== false;   // default true
    for (const f of Object.keys(DEMO_OPTIONAL)) {
      const c = app.querySelector(`input[name=${f}]:checked`);
      if (!c && required) { const m = document.getElementById("msg"); setText(m, "demo_missing"); m.hidden = false; return; }
      d[f] = c ? c.value : "";                       // "" is stored as NULL by the server
    }
    S.demographics = d;
    showAbout();
  };
}

function showAbout() {
  if (!S.cfg.interface.listening_situation) return createSession({});
  render(`<div class="panel"><h1>${tx("about_title")}</h1>
    <p>${tx("setting_text")}</p>${reqLegend()}
    <label class="block">${tx("device_q")}${REQ}</label>
    <div class="radios" role="radiogroup" aria-required="true">
      <label><input type="radio" name="device" value="headphones"> ${tx("device_headphones")}</label>
      <label><input type="radio" name="device" value="speakers"> ${tx("device_speakers")}</label>
    </div>
    <label class="block" for="hp">${tx("device_model_q")}</label>
    <input type="text" id="hp" maxlength="200" autocomplete="off">
    <label class="block">${tx("environment_q")}${REQ}</label>
    <div class="radios" role="radiogroup" aria-required="true">
      <label><input type="radio" name="env" value="quiet"> ${tx("environment_quiet")}</label>
      <label><input type="radio" name="env" value="some_noise"> ${tx("environment_some")}</label>
      <label><input type="radio" name="env" value="noisy"> ${tx("environment_noisy")}</label>
    </div>
    <label class="block">${tx("hearing_q")}</label>
    <div class="radios">
      <label><input type="radio" name="hear" value="no"> ${tx("hearing_no")}</label>
      <label><input type="radio" name="hear" value="yes"> ${tx("hearing_yes")}</label>
      <label><input type="radio" name="hear" value="na"> ${tx("hearing_na")}</label>
    </div>
    <p class="note" id="msg" hidden></p>
    <div class="actions"><button class="primary" id="go">${tx("next")}</button></div></div>`);
  document.getElementById("go").onclick = async (ev) => {
    const hear = app.querySelector("input[name=hear]:checked");
    const device = app.querySelector("input[name=device]:checked");
    const env = app.querySelector("input[name=env]:checked");
    if (!device || !env) {
      const m = document.getElementById("msg");
      setText(m, "setting_missing"); m.hidden = false;
      return;
    }
    ev.currentTarget.disabled = true;
    await createSession({
      listening_device: device.value, listening_environment: env.value,
      headphones_model: document.getElementById("hp").value, hearing_problems: hear ? hear.value : null,
    });
  };
}

function showWrongPassword() {
  render(`<div class="panel"><h1>${tx("interviewer_title")}</h1><p class="note">${tx("interviewer_wrong")}</p>
    <div class="actions"><button class="primary" id="again">${tx("next")}</button></div></div>`);
  document.getElementById("again").onclick = showWelcome;
}

/** Start the session of the current module. Later modules send the person_id of the first session and the saved answers. */
async function createSession(extra, followUp = false) {
  try {
    if (!followUp) S.profile = { ...(S.demographics || {}), ...extra };
    const res = await api("session", { method: "POST", body: {
      language: S.lang, invited_mode: S.invited, access_code: S.code, module: S.module, ...S.profile,
      ...(S.externalId ? { external_id: S.externalId } : {}),
      ...(followUp ? { person_id: S.personId } : {}),
    } });
    S.pid = res.participant_id;
    S.volumeUrl = res.volume_url;
    if (!followUp) S.personId = S.pid;
    if (S.mode === "online") {
      store.set("paq_pid", S.pid); store.set("paq_person", S.personId);
      store.set("paq_profile", JSON.stringify(S.profile));
    }
    if (followUp) return;
    if (isSoundwalkMode() || !res.volume_url) { S.volumeDone = true; return (S.hooks.instructions || showInstructions)(); }
    showVolume();
  } catch (e) {
    if (followUp) throw e;
    if (e.status === 403 && e.message.startsWith("access_code_")) return showInactive(e.message.slice(12));
    if (e.status === 429) return showInactive("too_many_sessions");
    if (e.status === 400 && e.message.startsWith("participant_id_")) { S.externalId = null; return showIdentifier(true); }
    showError(e);
  }
}

// ------------------------------------------------------------------ volume

/** Volume setting: the first volume_seconds of a random study clip, played in a loop. Not rated, not stored. */
function showVolume() {
  render(`<div class="panel"><h1>${tx("volume_title")}</h1><p>${tx("volume_text")}</p>
    <div class="actions"><button id="play">${tx("play")}</button>
    <span class="spacer"></span><button class="primary" id="go" disabled>${tx("volume_done")}</button></div>
    <p class="note" id="msg" hidden></p><p class="note" id="leftnote" hidden></p></div>`);
  const audio = new Audio(S.volumeUrl);
  active.clear();                         // not registered in `active`: the volume test keeps playing when the window loses focus (pausing there is annoying)
  const limit = S.cfg.volume_seconds;
  // loop the first `limit` seconds
  audio.ontimeupdate = () => { if (audio.currentTime >= limit) audio.currentTime = 0; };
  audio.onended = () => { audio.currentTime = 0; audio.play().catch(audioFailed); };
  const play = document.getElementById("play");
  const go = document.getElementById("go");
  audio.onplaying = () => { setText(play, "pause"); go.disabled = false; };
  audio.onpause = () => setText(play, "play");
  audio.onerror = () => audioFailed();
  play.onclick = () => {
    document.getElementById("leftnote").hidden = true;
    if (audio.paused) audio.play().catch(audioFailed);
    else audio.pause();
  };
  go.onclick = () => { audio.pause(); active.clear(); S.volumeDone = true; (S.hooks.instructions || showInstructions)(); };
}

/** A sound could not be loaded or played: say so instead of failing silently. */
function audioFailed(e) {
  if (e) console.error(e);
  const m = document.getElementById("msg");
  if (m) { setText(m, "audio_error"); m.hidden = false; }
}

function showInstructions() {
  const scale = [1, 2, 3, 4, 5].map((n) => `<li>${tx(`scale_${n}`)}</li>`).join("");
  render(`<div class="panel"><h1>${tx("instr_title")}</h1><p>${tx("instr_text")}</p>
    <ol class="muted">${scale}</ol>
    <div class="actions"><button class="primary" id="go">${tx("start")}</button></div></div>`);
  document.getElementById("go").onclick = () => loadNext();
}

// ------------------------------------------------------------------ rating of one recording

async function loadNext() {
  render(`<p class="muted"><span class="spinner"></span>${tx("loading")}</p>`);
  try {
    const res = await api("next", { query: { pid: S.pid } });
    if (res.done) return showEnd();
    // Initialize progress from actual API values on first clip
    if (!S.totalSteps) {
      S.totalSteps = res.item.n_total;
      S.currentStep = res.item.n_done;  // clips already completed
      S.completedBeforeCurrent = res.item.n_done;
      // Update progress bar to show starting position
      const startPct = res.item.n_total > 0 ? (res.item.n_done / res.item.n_total) * 100 : 0;
      const progressEl = document.getElementById("progress");
      const fullBar = document.getElementById("progress-bar-full");
      if (progressEl) progressEl.dataset.progress = startPct.toFixed(1);
      if (fullBar) fullBar.style.width = Math.max(2, startPct).toFixed(1) + "%";
    }
    showRating(res.item);
  } catch (e) { showError(e); }
}

const fmt = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

function showRating(item) {
  const sw = isSoundwalkMode() || item.soundwalk_mode === "soundwalk";
  const full = sw ? false : S.cfg.require_full_play;
  // The steps on the page of this clip, in the order set for the group, e.g. ["interview", "paq", "prss"]. The player stays on
  // the page. Everything is sent together with the last step, so a reload never leaves a half-finished clip.
  const steps = item.steps && item.steps.length ? item.steps : ["paq"];
  const isCircumplex = steps.includes("paq") && S.cfg.response_format === "circumplex";
  const scales = item.scales || {};
  const questions = item.questions || {};
  // Initial progress update for this clip
  // n_done is 0-indexed clip number, item.n_total is total clips in this module
  // For PAQ module, each clip has clipSteps steps, so total clip steps = item.n_total × clipSteps
  const clipSteps = S.clipSteps || 1;
  const totalClipSteps = item.n_total * clipSteps;
  setProgress("rate_label", { n: item.n_done + 1, total: totalClipSteps }, {
    current: S.currentStep,
    total: S.totalSteps
  });
  const rows = item.item_order.map((k) => `<tr data-key="${k}">
      <th scope="row" class="term" data-term="${k}">${esc(termOf(k))}</th>
      ${[1, 2, 3, 4, 5].map((n) => `<td><input type="radio" name="${k}" value="${n}" aria-label="${n}"></td>`).join("")}
    </tr>`).join("");
  const paqBody = isCircumplex ? `<p class="prompt" id="circumplex-prompt">${tx("circumplex_prompt")}</p>
      <div class="circumplex-wrap ${full ? "locked" : ""}" id="circumplex-wrap">
        <svg class="circumplex-svg" id="paq-circumplex" viewBox="-165 -135 330 270" tabindex="0" role="application" aria-labelledby="circumplex-prompt">
          <rect x="-100" y="-100" width="200" height="200" fill="var(--field)" stroke="var(--line)" stroke-width="1.5"/>
          <line x1="-100" y1="0" x2="100" y2="0" stroke="var(--line)" stroke-width="1"/>
          <line x1="0" y1="-100" x2="0" y2="100" stroke="var(--line)" stroke-width="1"/>
          <line x1="-100" y1="-100" x2="100" y2="100" stroke="var(--line)" stroke-width="1" stroke-dasharray="3 3" stroke-opacity=".6"/>
          <line x1="-100" y1="100" x2="100" y2="-100" stroke="var(--line)" stroke-width="1" stroke-dasharray="3 3" stroke-opacity=".6"/>
          <text x="0" y="-110" text-anchor="middle" data-i18n="circumplex_eventful">${esc(t("circumplex_eventful"))}</text>
          <text x="0" y="120" text-anchor="middle" data-i18n="circumplex_uneventful">${esc(t("circumplex_uneventful"))}</text>
          <text x="106" y="4" text-anchor="start" data-i18n="circumplex_pleasant">${esc(t("circumplex_pleasant"))}</text>
          <text x="-106" y="4" text-anchor="end" data-i18n="circumplex_unpleasant">${esc(t("circumplex_unpleasant"))}</text>
          <text class="quad" x="62" y="-72" text-anchor="middle" data-i18n="circumplex_vibrant">${esc(t("circumplex_vibrant"))}</text>
          <text class="quad" x="-62" y="-72" text-anchor="middle" data-i18n="circumplex_chaotic">${esc(t("circumplex_chaotic"))}</text>
          <text class="quad" x="-62" y="80" text-anchor="middle" data-i18n="circumplex_monotonous">${esc(t("circumplex_monotonous"))}</text>
          <text class="quad" x="62" y="80" text-anchor="middle" data-i18n="circumplex_calm">${esc(t("circumplex_calm"))}</text>
          <circle id="circumplex-marker" cx="0" cy="0" r="7" fill="var(--accent)" stroke="#fff" stroke-width="2" hidden/>
        </svg>
        <div class="muted circumplex-readout" id="circumplex-readout">${tx("circumplex_hint")}</div>
      </div>`
    : `<p class="prompt">${tx("rate_prompt")}</p>
      <table class="paq ${full ? "locked" : ""}" id="paq">
        <thead><tr><th></th>${[1, 2, 3, 4, 5].map((n) => `<th scope="col">${tx(`scale_${n}`)}</th>`).join("")}</tr></thead>
        <tbody>${rows}</tbody>
      </table>`;
  const stepHtml = (id) => {
    if (id === "paq") return `<div class="step" id="step-paq" hidden>
      ${paqBody}
      <p class="note" id="msg" hidden></p>
      <div class="actions"><span class="spacer"></span><button class="primary" id="submit" ${full || isCircumplex ? "disabled" : ""}>${tx(steps[steps.length - 1] === "paq" ? "rate_submit" : "rate_next")}</button></div></div>`;
    if (id === "interview") return `<div class="step interview" id="step-interview" hidden>
      <h2>${tx("interview_title")}</h2><p>${tx("interview_text")}</p>
      <div class="actions"><button class="primary" id="interview-done">${tx("interview_button")}</button></div></div>`;
    if (id === "comment") {
      const maxLen = S.cfg.comment?.max_length ?? 500;
      const optional = S.cfg.comment?.optional ?? true;
      return `<div class="step comment" id="step-comment" hidden>
      <h2>${tx("comment_label")}${optional ? ` <span class="muted">(${tx("comment_optional")})</span>` : ""}</h2>
      <textarea id="comment-input" maxlength="${maxLen}" placeholder="${t("comment_placeholder")}" style="width:80%;min-height:100px"></textarea>
      <p class="note muted" id="comment-counter">${t("comment_counter", { n: 0, max: maxLen })}</p>
      <p class="note" id="msg-comment" hidden></p>
      <div class="actions"><span class="spacer"></span><button class="primary" id="comment-next">${tx(steps[steps.length - 1] === "comment" ? "rate_submit" : "rate_next")}</button></div></div>`;
    }
    const qs = questions[id];
    if (qs) {
      const introKey = `${id}_intro`;
      const hasIntro = t(introKey) !== introKey;
      const hasReq = qs.some((q) => q.required !== false);
      const qBody = qs.map((q) => {
        const req = q.required !== false;
        const stem = `<label class="block" for="q-${id}-${esc(q.id)}">${tx(`${id}_q_${q.id}`)}${req ? ' <span class="req" aria-hidden="true">*</span>' : ""}</label>`;
        if (q.type === "text") {
          const max = q.max_length || 500;
          return `<div class="survey-q" data-qid="${esc(q.id)}">${stem}${q.multiline
            ? `<textarea id="q-${id}-${esc(q.id)}" maxlength="${max}" rows="4" style="width:100%"${req ? ' aria-required="true"' : ""}></textarea>`
            : `<input type="text" id="q-${id}-${esc(q.id)}" maxlength="${max}" autocomplete="off" style="width:80%"${req ? ' aria-required="true"' : ""}>`}</div>`;
        }
        if (q.type === "single" || q.type === "multiple") {
          const inputType = q.type === "single" ? "radio" : "checkbox";
          const opts = (q.options || []).map((o) =>
            `<label><input type="${inputType}" name="q-${id}-${esc(q.id)}" value="${esc(o)}"> ${tx(`${id}_q_${q.id}_${o}`)}</label>`).join("");
          return `<div class="survey-q" data-qid="${esc(q.id)}">${stem}<div class="radios"${req && q.type === "single" ? ' role="radiogroup" aria-required="true"' : ""}>${opts}</div></div>`;
        }
        if (q.type === "scale") {
          const pts = Array.from({ length: q.points || 5 }, (_, i) => i + 1);
          return `<div class="survey-q" data-qid="${esc(q.id)}">${stem}
            <div class="anchors"><span>${tx(`${id}_q_${q.id}_low`)}</span><span>${tx(`${id}_q_${q.id}_high`)}</span></div>
            <div class="radios"${req ? ' role="radiogroup" aria-required="true"' : ""}>${pts.map((n) => `<label><input type="radio" name="q-${id}-${esc(q.id)}" value="${n}" aria-label="${n}"> ${n}</label>`).join("")}</div></div>`;
        }
        return "";
      }).join("");
      return `<div class="step questions" id="step-${id}" data-questions="${id}" hidden>
      <h2>${tx(`${id}_title`)}</h2>${hasIntro ? `<p class="muted">${tx(introKey)}</p>` : ""}${hasReq ? `<p class="muted req-legend">${tx("required_legend")}</p>` : ""}${qBody}
      <p class="note" id="msg-${id}" hidden></p>
      <div class="actions"><span class="spacer"></span><button class="primary" id="go-${id}">${tx(steps[steps.length - 1] === id ? "rate_submit" : "rate_next")}</button></div></div>`;
    }
    const sc = scales[id];
    if (!sc) return "";
    const pts = Array.from({ length: sc.points }, (_, i) => i + 1);
    return `<div class="step scale" id="step-${id}" data-scale="${id}" hidden>
      <p class="prompt">${tx(`${id}_instr`)}</p>
      <div class="anchors"><span>${tx(`${id}_low`)}</span><span>${tx(`${id}_high`)}</span></div>
      <table class="paq scale7" id="tbl-${id}">
        <thead><tr><th></th>${pts.map((n) => `<th scope="col">${n}</th>`).join("")}</tr></thead>
        <tbody>${sc.items.map((k, i) => `<tr data-key="${k}"><th scope="row" class="term">${tx(`${id}_item_${i + 1}`)}</th>
          ${pts.map((n) => `<td><input type="radio" name="${id}_${k}" value="${n}" aria-label="${n}"></td>`).join("")}</tr>`).join("")}</tbody>
      </table>
      <p class="note" id="msg-${id}" hidden></p>
      <div class="actions"><span class="spacer"></span><button class="primary" id="go-${id}">${tx(steps[steps.length - 1] === id ? "rate_submit" : "rate_next")}</button></div></div>`;
  };
  const mediaHtml = sw
    ? `<div class="location-card"><h2>${esc(item.label || "")}</h2></div>`
    : `<div class="player">
      <button class="primary" id="play">${tx("play")}</button>
      <div class="bar"><span id="fill"></span></div>
      <div class="status" id="status"></div>
    </div>`;
  render(`<div class="panel"><h1>${tx("rate_label", { n: item.n_done + 1, total: item.n_total })}</h1>
    ${mediaHtml}
    <p class="note" id="leftnote" hidden></p>
    ${steps.map(stepHtml).join("")}</div>`);

  const gps = captureGps();
  const audio = sw ? null : new Audio(item.url);
  active.clear(); if (audio) active.add(audio);
  const play = document.getElementById("play");
  const status = document.getElementById("status");
  const fill = document.getElementById("fill");
  const table = document.getElementById("paq");
  const circWrap = document.getElementById("circumplex-wrap");
  const circSvg = document.getElementById("paq-circumplex");
  const circMarker = document.getElementById("circumplex-marker");
  const circReadout = document.getElementById("circumplex-readout");
  const submit = document.getElementById("submit");
  if (full && status) setText(status, "rate_listen");

  // steps: with listening enforced only the rating (locked) is visible before the clip was heard; the other steps appear afterwards
  let heard = !full;
  let idx = 0;
  let ratings = null, paqMs = null, paqSince = null;
  let point = null;
  const setPoint = (x, y) => {
    const cx = Math.round(Math.max(-1, Math.min(1, x)) * 10000) / 10000;
    const cy = Math.round(Math.max(-1, Math.min(1, y)) * 10000) / 10000;
    point = { iso_pleasant: cx, iso_eventful: cy };
    if (circMarker) {
      circMarker.setAttribute("cx", String(cx * 100));
      circMarker.setAttribute("cy", String(-cy * 100));
      circMarker.removeAttribute("hidden");
    }
    if (circReadout) circReadout.textContent = `x: ${cx.toFixed(2)}, y: ${cy.toFixed(2)}`;
    if (submit && heard && ratings === null) submit.disabled = false;
  };
  if (circSvg) {
    const moveFromEvent = (e) => {
      if (!heard) return;
      const ctm = circSvg.getScreenCTM();
      if (!ctm) return;
      const pt = circSvg.createSVGPoint();
      pt.x = e.clientX; pt.y = e.clientY;
      const u = pt.matrixTransform(ctm.inverse());
      setPoint(u.x / 100, -u.y / 100);
    };
    let dragging = false;
    circSvg.addEventListener("pointerdown", (e) => {
      if (!heard) return;
      if (e.pointerType === "mouse" && e.button !== 0) return;
      dragging = true;
      circSvg.setPointerCapture(e.pointerId);
      circSvg.focus();
      moveFromEvent(e);
    });
    circSvg.addEventListener("pointermove", (e) => { if (dragging) moveFromEvent(e); });
    circSvg.addEventListener("pointerup", () => { dragging = false; });
    circSvg.addEventListener("pointercancel", () => { dragging = false; });
    circSvg.addEventListener("keydown", (e) => {
      if (!heard) return;
      const step = e.shiftKey ? 0.1 : 0.05;
      const cur = point || { iso_pleasant: 0, iso_eventful: 0 };
      if (e.key === "ArrowLeft") { e.preventDefault(); setPoint(cur.iso_pleasant - step, cur.iso_eventful); }
      else if (e.key === "ArrowRight") { e.preventDefault(); setPoint(cur.iso_pleasant + step, cur.iso_eventful); }
      else if (e.key === "ArrowUp") { e.preventDefault(); setPoint(cur.iso_pleasant, cur.iso_eventful + step); }
      else if (e.key === "ArrowDown") { e.preventDefault(); setPoint(cur.iso_pleasant, cur.iso_eventful - step); }
      else if (e.key === "Home") { e.preventDefault(); setPoint(0, 0); }
    });
  }
  const answers = {};
  let ivShown = false;
  const logStep = (event) => api("interview", { method: "POST", body: {
    participant_id: S.pid, presentation_id: item.presentation_id, event } }).catch(() => {});
  const showSteps = () => {
    steps.forEach((id, i) => {
      const el = document.getElementById(`step-${id}`);
      if (el) el.hidden = !(i === idx && (id === "paq" || heard));
    });
    if (steps[idx] === "paq" && heard && paqSince === null) paqSince = performance.now();
    if (steps[idx] === "interview" && heard && !ivShown) { ivShown = true; logStep("shown"); }
  };
  const showMsg = (id, text) => {
    const m = document.getElementById(id);
    m.innerHTML = text;                                   // text comes from tx(): a span that follows language changes
    m.hidden = false;
  };
  const finishClip = async () => {
    try {
      // Send comment if present
      if (answers.comment !== undefined && answers.comment !== "") {
        await api("comment", { method: "POST", body: {
          participant_id: S.pid, comment_text: answers.comment } });
      }
      const qAnswers = {};
      for (const id of steps.filter((s) => questions[s])) qAnswers[id] = answers[id];
      const payload = isCircumplex
        ? { participant_id: S.pid, presentation_id: item.presentation_id, iso_pleasant: ratings.iso_pleasant, iso_eventful: ratings.iso_eventful, scales: answers, questions: qAnswers, language: S.lang, rt_ms: paqMs }
        : { participant_id: S.pid, presentation_id: item.presentation_id, ratings, scales: answers, questions: qAnswers, language: S.lang, rt_ms: paqMs };
      const g = gps.get();
      if (g) payload.gps = g;
      const res = await api("response", { method: "POST", body: payload });
      if (audio) audio.pause();
      active.clear();
      // Update progress after clip is successfully submitted (item.n_done is 0-indexed clip number)
      // After completing clip 0, we're at 1/N progress; after clip 1, we're at 2/N, etc.
      updateClipProgress(item.n_done, item.n_total);
      if (res.done) showEnd(); else loadNext();
    } catch (e) {
      document.querySelectorAll(".step button.primary").forEach((b) => { b.disabled = false; });
      if (e.status === 400 || e.status === 409) { const errStep = steps[Math.min(idx, steps.length - 1)]; const id = errStep === "paq" ? "msg" : `msg-${errStep}`; const m = document.getElementById(id) || document.getElementById("leftnote"); m.textContent = e.message; m.hidden = false; }
      else showError(e);
    }
  };
  const nextStep = () => {
    idx += 1;
    // Don't update progress here - progress advances per CLIP, not per rating step
    if (idx >= steps.length) return finishClip();
    showSteps();
    document.getElementById(`step-${steps[idx]}`).scrollIntoView({ block: "nearest" });
  };
  // Comment counter update
  const commentInput = document.getElementById("comment-input");
  if (commentInput) {
    const maxLen = parseInt(commentInput.maxLength);
    const counter = document.getElementById("comment-counter");
    const updateCounter = () => {
      const n = commentInput.value.length;
      if (counter) counter.textContent = t("comment_counter", { n: n, max: maxLen });
    };
    commentInput.addEventListener("input", updateCounter);
    updateCounter(); // initial count
  }
  
  const ivBtn = document.getElementById("interview-done");
  if (ivBtn) ivBtn.onclick = async () => { ivBtn.disabled = true; await logStep("done"); nextStep(); };
  
  // Comment step handler
  const commentNextBtn = document.getElementById("comment-next");
  if (commentNextBtn) {
    commentNextBtn.onclick = () => {
      const optional = S.cfg.comment?.optional ?? true;
      const commentText = commentInput.value.trim();
      if (!optional && commentText === "") {
        showMsg("msg-comment", tx("comment_required"));
        commentInput.focus();
        return;
      }
      answers.comment = commentText;
      document.getElementById("comment-next").disabled = true;
      nextStep();
    };
  }
  
  for (const id of steps) {
    const qs = questions[id];
    if (qs) {
      document.getElementById(`go-${id}`).onclick = () => {
        const got = {};
        for (const q of qs) {
          const req = q.required !== false;
          if (q.type === "text") {
            const v = document.getElementById(`q-${id}-${q.id}`).value.trim();
            if (req && v === "") { showMsg(`msg-${id}`, tx("rate_incomplete_all")); return; }
            got[q.id] = v === "" ? null : v;
          } else if (q.type === "single" || q.type === "scale") {
            const c = document.querySelector(`input[name="q-${id}-${q.id}"]:checked`);
            if (!c) {
              if (req) { showMsg(`msg-${id}`, tx("rate_incomplete_all")); return; }
              got[q.id] = null;
              continue;
            }
            got[q.id] = q.type === "scale" ? Number(c.value) : c.value;
          } else {
            const vals = Array.from(document.querySelectorAll(`input[name="q-${id}-${q.id}"]:checked`)).map((c) => c.value);
            if (req && vals.length === 0) { showMsg(`msg-${id}`, tx("rate_incomplete_all")); return; }
            got[q.id] = vals.length ? vals : null;
          }
        }
        answers[id] = got;
        document.getElementById(`go-${id}`).disabled = true;
        nextStep();
      };
      continue;
    }
    const sc = scales[id];
    if (!sc) continue;
    document.getElementById(`go-${id}`).onclick = () => {
      const got = {};
      for (const k of sc.items) {
        const c = document.querySelector(`#tbl-${id} input[name=${id}_${k}]:checked`);
        if (!c) {
          showMsg(`msg-${id}`, tx("rate_incomplete_all"));
          document.querySelector(`#tbl-${id} tr[data-key=${k}]`).scrollIntoView({ block: "center" });
          return;
        }
        got[k] = Number(c.value);
      }
      answers[id] = got;
      document.getElementById(`go-${id}`).disabled = true;
      nextStep();
    };
  }
  if (submit) submit.onclick = () => {
    if (isCircumplex) {
      if (!point) { showMsg("msg", tx("circumplex_missing")); return; }
      ratings = point;
    } else {
      const r = {};
      for (const k of item.item_order) {
        const c = table.querySelector(`input[name=${k}]:checked`);
        if (!c) {
          showMsg("msg", tx("rate_incomplete"));
          table.querySelector(`tr[data-key=${k}]`).scrollIntoView({ block: "center" });
          return;
        }
        r[k] = Number(c.value);
      }
      ratings = r;
    }
    paqMs = paqSince === null ? null : Math.round(performance.now() - paqSince);
    submit.disabled = true;
    nextStep();
  };
  showSteps();

  if (audio) {
    const log = (event) => api("play", { method: "POST", body: {
      participant_id: S.pid, presentation_id: item.presentation_id, event, at_ms: Math.round(audio.currentTime * 1000),
    } }).catch(() => {});

    audio.onerror = () => { status.className = "status err"; setText(status, "audio_error"); };
    audio.onplaying = () => { setText(play, "pause"); log("play"); };
    audio.onpause = () => { if (!audio.ended) { setText(play, "play"); log("pause"); } };
    audio.ontimeupdate = () => {
      if (audio.duration) fill.style.width = `${(100 * audio.currentTime) / audio.duration}%`;
      if (!audio.ended && audio.currentTime > 0) {
        status.className = "status";
        status.removeAttribute("data-i18n");
        status.textContent = `${fmt(audio.currentTime)} / ${fmt(audio.duration || S.cfg.clip_duration_s)}`;
      }
    };
    audio.onended = async () => {
      await log("ended");               // must reach the server before the answer does
      fill.style.width = "100%";
      status.className = "status ok";
      setText(status, "rate_heard");
      setText(play, "replay");
      play.disabled = !S.cfg.allow_replay;
      if (table) table.classList.remove("locked");
      if (circWrap) circWrap.classList.remove("locked");
      if (submit && ratings === null && (!isCircumplex || point !== null)) submit.disabled = false;
      heard = true;
      showSteps();
    };
    play.onclick = () => {
      document.getElementById("leftnote").hidden = true;
      if (audio.paused) audio.play().catch(() => { status.className = "status err"; setText(status, "audio_error"); });
      else audio.pause();
    };
  }
}

async function showNextPart(next) {
  setProgress(null);
  render(`<p class="muted"><span class="spinner"></span>${tx("loading")}</p>`);
  try {
    await useModule(next);                                  // configuration of the next module
    if (S.hooks.afterConsent) S.hooks.afterConsent();       // e.g. start loading the embedding model while the page is read
    await createSession({}, true);                          // the next session now, so that a reload continues in the new part
  } catch (e) { return showError(e); }
  const n = S.modules.indexOf(next) + 1;
  const totalModules = S.modules.length;
  
  // Calculate completed steps from previous modules
  const runModules = S.cfg.modules || ["paq"];
  let completed = 0;
  for (let i = 0; i < runModules.length; i++) {
    if (runModules[i] === next) break;
    if (runModules[i] === "paq") {
      const clipsPerParticipant = S.cfg.stimuli?.clips_per_participant || 0;
      const clips = clipsPerParticipant > 0 ? clipsPerParticipant : 10;
      completed += clips * (S.cfg.clip_steps || 1);
    } else {
      completed += 1;
    }
  }
  
  // Update progress bar for the new module
  S.currentStep = completed;
  setProgress("part_title", { n: n, total: totalModules }, {
    current: S.currentStep,
    total: S.totalSteps
  });
  
  render(`<div class="panel part"><h1>${tx("part_title", { n, total: totalModules })}</h1><p>${tx("part_text")}</p>
    <div class="actions"><button class="primary" id="go">${tx("start")}</button></div></div>`);
  document.getElementById("go").onclick = () => (S.volumeUrl && !S.volumeDone ? showVolume() : (S.hooks.instructions || showInstructions)());
}

/** The module is finished: if another module follows, start it after a short page; otherwise the end page. */
async function showEnd() {
  const curIdx = S.modules.indexOf(S.module);
  const next = curIdx >= 0 ? S.modules[curIdx + 1] : null;
  if (next) return showNextPart(next);
  
  // Update progress bar to 100% before showing the end screen
  S.currentStep = S.totalSteps;
  setProgress("end_title", {}, {
    current: S.currentStep,
    total: S.totalSteps
  });
  
  store.del("paq_pid"); store.del("paq_person"); store.del("paq_profile");
  setProgress(null);
  render(`<div class="panel"><h1>${tx("end_title")}</h1><p>${tx("end_text")}</p>
    <div id="credits" class="credits" hidden><h2>${tx("credits")}</h2><div id="credits-body"></div></div></div>`);
  // credits for the recordings, shown only after the task so they cannot bias the answers.
  // credits.html has one paragraph in English and one in German, then a list of recordings.
  if (!S.cfg.interface.show_credits) return;
  fetch("credits.html", { cache: "no-store" })
    .then((r) => (r.ok ? r.text() : Promise.reject()))
    .then((html) => {
      const doc = new DOMParser().parseFromString(html, "text/html");
      const paras = [...doc.querySelectorAll(".panel > p")];
      const list = doc.querySelector(".panel ul");
      if (!paras.length && !list) return;
      const body = document.getElementById("credits-body");
      paras.slice(0, 2).forEach((p, i) => {
        const el = document.importNode(p, true);
        el.dataset.lang = i === 0 ? "en" : "de";
        el.hidden = el.dataset.lang !== S.lang;
        body.appendChild(el);
      });
      if (list) body.appendChild(document.importNode(list, true));
      body.querySelectorAll("a").forEach((a) => { a.target = "_blank"; a.rel = "noopener"; });
      document.getElementById("credits").hidden = false;
    })
    .catch(() => {});
}

export { S, useModule, t, tx, esc, setText, render, showError, setProgress, api, store, active, showInactive, audioFailed, relabel, showEnd };

init();
