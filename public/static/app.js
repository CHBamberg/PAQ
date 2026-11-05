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
  demographics: null,
  module: "paq",        // the module this link runs (from the configuration)
  mode: "online",       // RGT only: "interviewer" with ?mode=interviewer
  token: null,          // interviewer password (header of every request)
  hooks: {},            // set by a module script (static/rgt.js) to replace the PAQ steps after the volume page
};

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

function setProgress(key, vars = {}) {
  const el = document.getElementById("progress");
  if (!key) { delete el.dataset.i18n; el.textContent = ""; return; }
  setText(el, key, vars);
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
  if (S.module !== "paq") {
    // the module's own steps (static/rgt.js); texts keep working through the "<module>_<key>" rule in t()
    S.mode = params.get("mode") === "interviewer" && S.cfg.interviewer_enabled ? "interviewer" : "online";
    try { await import(`./${S.module}.js`); } catch (e) { return showError(e); }
  }
  await loadTexts(S.cfg.texts);
  installPauseOnLeave();
  S.lang = initialLanguage();
  const sw = document.getElementById("lang-switch");
  sw.innerHTML = S.cfg.languages.map((l) =>
    `<button type="button" data-lang="${l}" lang="${l}">${esc(LANG_NAMES[l] || l.toUpperCase())}</button>`).join("");
  sw.querySelectorAll("button").forEach((b) => { b.onclick = () => switchLanguage(b.dataset.lang); });
  sw.hidden = S.cfg.languages.length < 2;
  applyLanguage();

  if (!S.cfg.module_enabled) {
    return render(`<div class="panel"><h1>${tx("module_off_title")}</h1><p>${tx("module_off_text")}</p></div>`);
  }
  if (S.cfg.block_mobile && isMobile() && S.mode !== "interviewer") {
    return render(`<div class="panel"><h1>${tx("mobile_title")}</h1><p>${tx("mobile_text")}</p></div>`);
  }

  const saved = store.get("paq_pid");
  if (saved && S.mode === "online") {
    try {
      const st = await api("state", { query: { pid: saved } });
      if (!st.finished) return showResume(saved);
    } catch { /* unknown participant: start again */ }
    store.del("paq_pid");
  }
  if (S.cfg.require_code && S.mode === "online") {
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
  document.getElementById("no").onclick = () => { store.del("paq_pid"); showWelcome(); };
}

function showWelcome() {
  const iv = S.mode === "interviewer" ? `
    <h2>${tx("interviewer_title")}</h2><p class="muted">${tx("interviewer_text")}</p>
    <label class="block" for="pw">${tx("interviewer_password")}</label>
    <input type="password" id="pw" autocomplete="off">` : "";
  render(`<div class="panel"><h1>${tx("welcome_title")}</h1>
    <p>${tx("welcome_text")}</p><p>${tx("consent_text")}</p>
    <label class="check"><input type="checkbox" id="consent"> <span>${tx("consent_check")}</span></label>
    ${iv}
    <div class="actions"><button class="primary" id="go" disabled>${tx("start")}</button></div></div>`);
  const consent = document.getElementById("consent");
  const go = document.getElementById("go");
  consent.onchange = () => { go.disabled = !consent.checked; };
  go.onclick = () => {
    if (S.mode === "interviewer") {
      S.token = document.getElementById("pw").value.trim();
      if (!S.token) return;
    }
    if (S.hooks.afterConsent) S.hooks.afterConsent();
    if (S.cfg.interface.demographics) showDemographics(); else showAbout();
  };
}

// ------------------------------------------------------------------ demographics (sent with the session)

const DEMO = {
  age_group: ["18-24", "25-34", "35-44", "45-54", "55-64", "65+", "na"],
  gender: ["female", "male", "diverse", "na"],
  first_language: ["de", "en", "other", "na"],
  sound_expertise: ["none", "hobby", "professional", "na"],
  residence: ["city", "town", "rural", "na"],
};

function showDemographics() {
  const group = (field) => `<label class="block">${tx(`demo_${field}_q`)}</label>
    <div class="radios">${DEMO[field].map((v) =>
      `<label><input type="radio" name="${field}" value="${v}"> ${tx(`demo_${field}_${v}`)}</label>`).join("")}</div>`;
  render(`<div class="panel"><h1>${tx("demo_title")}</h1><p>${tx("demo_text")}</p>
    ${Object.keys(DEMO).map(group).join("")}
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
    S.demographics = d;
    showAbout();
  };
}

function showAbout() {
  if (!S.cfg.interface.listening_situation) return createSession({});
  render(`<div class="panel"><h1>${tx("about_title")}</h1>
    <p>${tx("setting_text")}</p>
    <label class="block">${tx("device_q")}</label>
    <div class="radios">
      <label><input type="radio" name="device" value="headphones"> ${tx("device_headphones")}</label>
      <label><input type="radio" name="device" value="speakers"> ${tx("device_speakers")}</label>
    </div>
    <label class="block" for="hp">${tx("device_model_q")}</label>
    <input type="text" id="hp" maxlength="200" autocomplete="off">
    <label class="block">${tx("environment_q")}</label>
    <div class="radios">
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

async function createSession(extra) {
  try {
    const res = await api("session", { method: "POST", body: {
      language: S.lang, invited_mode: S.invited, access_code: S.code, ...(S.demographics || {}), ...extra,
    } });
    S.pid = res.participant_id;
    S.volumeUrl = res.volume_url;
    if (S.mode === "online") store.set("paq_pid", S.pid);
    showVolume();
  } catch (e) {
    if (e.status === 403 && S.mode === "interviewer" && !e.message.startsWith("access_code_")) {
      S.token = null;
      return render(`<div class="panel"><h1>${tx("interviewer_title")}</h1><p class="note">${tx("interviewer_wrong")}</p>
        <div class="actions"><button class="primary" id="again">${tx("next")}</button></div></div>`),
        (document.getElementById("again").onclick = showWelcome);
    }
    if (e.status === 403 && e.message.startsWith("access_code_")) return showInactive(e.message.slice(12));
    if (e.status === 429) return showInactive("too_many_sessions");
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
  active.clear(); active.add(audio);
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
  go.onclick = () => { audio.pause(); active.clear(); (S.hooks.instructions || showInstructions)(); };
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
    showRating(res.item);
  } catch (e) { showError(e); }
}

const fmt = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

function showRating(item) {
  const full = S.cfg.require_full_play;
  setProgress("rate_label", { n: item.n_done + 1, total: item.n_total });
  const rows = item.item_order.map((k) => `<tr data-key="${k}">
      <th scope="row" class="term" data-term="${k}">${esc(termOf(k))}</th>
      ${[1, 2, 3, 4, 5].map((n) => `<td><input type="radio" name="${k}" value="${n}" aria-label="${n}"></td>`).join("")}
    </tr>`).join("");
  render(`<div class="panel"><h1>${tx("rate_label", { n: item.n_done + 1, total: item.n_total })}</h1>
    <div class="player">
      <button class="primary" id="play">${tx("play")}</button>
      <div class="bar"><span id="fill"></span></div>
      <div class="status" id="status"></div>
    </div>
    <p class="note" id="leftnote" hidden></p>
    <p class="prompt">${tx("rate_prompt")}</p>
    <table class="paq ${full ? "locked" : ""}" id="paq">
      <thead><tr><th></th>${[1, 2, 3, 4, 5].map((n) => `<th scope="col">${tx(`scale_${n}`)}</th>`).join("")}</tr></thead>
      <tbody>${rows}</tbody>
    </table>
    <p class="note" id="msg" hidden></p>
    <div class="actions"><span class="spacer"></span><button class="primary" id="submit" ${full ? "disabled" : ""}>${tx("rate_submit")}</button></div></div>`);

  const audio = new Audio(item.url);
  active.clear(); active.add(audio);
  const play = document.getElementById("play");
  const status = document.getElementById("status");
  const fill = document.getElementById("fill");
  const table = document.getElementById("paq");
  const submit = document.getElementById("submit");
  let unlockedAt = full ? null : performance.now();
  if (full) setText(status, "rate_listen");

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
    table.classList.remove("locked");
    submit.disabled = false;
    if (unlockedAt === null) unlockedAt = performance.now();
  };
  play.onclick = () => {
    document.getElementById("leftnote").hidden = true;
    if (audio.paused) audio.play().catch(() => { status.className = "status err"; setText(status, "audio_error"); });
    else audio.pause();
  };

  submit.onclick = async () => {
    const ratings = {};
    for (const k of item.item_order) {
      const c = table.querySelector(`input[name=${k}]:checked`);
      if (!c) {
        const m = document.getElementById("msg");
        setText(m, "rate_incomplete"); m.hidden = false;
        table.querySelector(`tr[data-key=${k}]`).scrollIntoView({ block: "center" });
        return;
      }
      ratings[k] = Number(c.value);
    }
    submit.disabled = true;
    try {
      const res = await api("response", { method: "POST", body: {
        participant_id: S.pid, presentation_id: item.presentation_id, ratings, language: S.lang,
        rt_ms: unlockedAt === null ? null : Math.round(performance.now() - unlockedAt),
      } });
      audio.pause(); active.clear();
      if (res.done) showEnd(); else loadNext();
    } catch (e) {
      submit.disabled = false;
      if (e.status === 400 || e.status === 409) {
        const m = document.getElementById("msg");
        m.textContent = e.message; m.hidden = false;
      } else showError(e);
    }
  };
}

function showEnd() {
  store.del("paq_pid");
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

export { S, t, tx, esc, setText, render, showError, setProgress, api, store, active, showInactive, audioFailed, relabel, showEnd };

init();
