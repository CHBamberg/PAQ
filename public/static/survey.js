// Generic renderer for recording-based JSON questionnaire modules (kind = "survey").
// Loaded dynamically by app.js for any enabled survey module; no per-module JS is needed.

import { S, t, tx, esc, setText, render, showError, setProgress, initModuleProgress, api, active, showEnd, isSoundwalkMode, captureGps } from "./app.js";

const REQ = '<span class="req" aria-hidden="true">*</span>';
const fmt = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

function renderQuestion(mod, q) {
  const req = q.required !== false;
  const stem = `<label class="block" for="sq-${esc(q.id)}">${tx(`${mod}_q_${q.id}`)}${req ? REQ : ""}</label>`;
  if (q.type === "text") {
    const max = q.max_length || 500;
    const ctrl = q.multiline
      ? `<textarea id="sq-${esc(q.id)}" maxlength="${max}" rows="4" style="width:100%"${req ? ' aria-required="true"' : ""}></textarea>`
      : `<input type="text" id="sq-${esc(q.id)}" maxlength="${max}" autocomplete="off"${req ? ' aria-required="true"' : ""}>`;
    return `<div class="survey-q" data-qid="${esc(q.id)}">${stem}${ctrl}</div>`;
  }
  if (q.type === "single" || q.type === "multiple") {
    const inputType = q.type === "single" ? "radio" : "checkbox";
    const opts = (q.options || []).map((opt) =>
      `<label><input type="${inputType}" name="sq_${esc(q.id)}" value="${esc(opt)}"> ${tx(`${mod}_q_${q.id}_${opt}`)}</label>`
    ).join("");
    return `<div class="survey-q" data-qid="${esc(q.id)}">${stem}<div class="radios"${req && q.type === "single" ? ' role="radiogroup" aria-required="true"' : ""}>${opts}</div></div>`;
  }
  if (q.type === "scale") {
    const pts = Array.from({ length: q.points || 5 }, (_, i) => i + 1);
    const radios = pts.map((n) =>
      `<label><input type="radio" name="sq_${esc(q.id)}" value="${n}" aria-label="${n}"> ${n}</label>`
    ).join("");
    return `<div class="survey-q" data-qid="${esc(q.id)}">${stem}`
      + `<div class="anchors"><span>${tx(`${mod}_q_${q.id}_low`)}</span><span>${tx(`${mod}_q_${q.id}_high`)}</span></div>`
      + `<div class="radios"${req ? ' role="radiogroup" aria-required="true"' : ""}>${radios}</div></div>`;
  }
  return "";
}

async function loadNextSurvey() {
  render(`<p class="muted"><span class="spinner"></span>${tx("loading")}</p>`);
  try {
    const res = await api("next", { query: { pid: S.pid } });
    if (res.done) return showEnd();
    showSurveyItem(res.item);
  } catch (e) { showError(e); }
}

function showSurveyItem(item) {
  const mod = S.module;
  const sw = isSoundwalkMode() || item.soundwalk_mode === "soundwalk";
  const standalone = Boolean(item.standalone);
  const full = (sw || standalone) ? false : S.cfg.require_full_play;
  const qs = S.cfg.questions || [];
  const hasReq = qs.some((q) => q.required !== false);
  const introKey = `${mod}_intro`;
  const hasIntro = t(introKey) !== introKey;

  if (item.n_total > 0) {
    S.moduleTotals[mod] = item.n_total;
    initModuleProgress(S.cfg, mod);
  }
  S.currentStep = (S.completedBeforeCurrent || 0) + item.n_done;
  setProgress("rate_label", { n: item.n_done + 1, total: item.n_total }, {
    current: S.currentStep,
    total: S.totalSteps,
  });

  const mediaHtml = standalone
    ? ""
    : (sw
      ? `<div class="location-card"><h2>${esc(item.label || "")}</h2></div>`
      : `<div class="player">
      <button class="primary" id="play">${tx("play")}</button>
      <div class="bar"><span id="fill"></span></div>
      <div class="status" id="status"></div>
    </div>`);

  render(`<div class="panel">
    <h1>${tx(`${mod}_title`)}${standalone ? "" : ` <span class="muted">(${tx("rate_label", { n: item.n_done + 1, total: item.n_total })})</span>`}</h1>
    ${mediaHtml}
    <p class="note" id="leftnote" hidden></p>
    <div id="survey-form" class="${full ? "paq locked" : ""}">
      ${hasIntro ? `<p>${tx(introKey)}</p>` : ""}
      ${hasReq ? `<p class="muted req-legend">${tx("required_legend")}</p>` : ""}
      ${qs.map((q) => renderQuestion(mod, q)).join("")}
      <p class="note" id="msg" hidden></p>
      <div class="actions"><span class="spacer"></span><button class="primary" id="submit" ${full ? "disabled" : ""}>${tx("submit")}</button></div>
    </div></div>`);

  const gps = captureGps();
  const audio = (sw || standalone) ? null : new Audio(item.url);
  active.clear(); if (audio) active.add(audio);
  const play = document.getElementById("play");
  const status = document.getElementById("status");
  const fill = document.getElementById("fill");
  const form = document.getElementById("survey-form");
  const msg = document.getElementById("msg");
  const btn = document.getElementById("submit");
  if (full && status) setText(status, "rate_listen");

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
      await log("ended");
      fill.style.width = "100%";
      status.className = "status ok";
      setText(status, "rate_heard");
      setText(play, "replay");
      play.disabled = !S.cfg.allow_replay;
      if (form) form.classList.remove("locked");
      if (btn) btn.disabled = false;
    };
    play.onclick = () => {
      document.getElementById("leftnote").hidden = true;
      if (audio.paused) audio.play().catch(() => { status.className = "status err"; setText(status, "audio_error"); });
      else audio.pause();
    };
  }

  btn.onclick = async () => {
    const answers = {};
    for (const q of qs) {
      const req = q.required !== false;
      const box = document.querySelector(`.survey-q[data-qid="${q.id}"]`);
      if (q.type === "text") {
        const el = document.getElementById(`sq-${q.id}`);
        const v = (el ? el.value : "").trim();
        if (!v && req) {
          msg.textContent = t("demo_missing"); msg.hidden = false;
          if (el) el.focus();
          return;
        }
        answers[q.id] = v || null;
      } else if (q.type === "single") {
        const c = box ? box.querySelector(`input[name="sq_${q.id}"]:checked`) : null;
        if (!c && req) {
          msg.textContent = t("demo_missing"); msg.hidden = false;
          if (box) box.scrollIntoView({ block: "center" });
          return;
        }
        answers[q.id] = c ? c.value : null;
      } else if (q.type === "multiple") {
        const cs = box ? [...box.querySelectorAll(`input[name="sq_${q.id}"]:checked`)].map((x) => x.value) : [];
        if (!cs.length && req) {
          msg.textContent = t("demo_missing"); msg.hidden = false;
          if (box) box.scrollIntoView({ block: "center" });
          return;
        }
        answers[q.id] = cs;
      } else if (q.type === "scale") {
        const c = box ? box.querySelector(`input[name="sq_${q.id}"]:checked`) : null;
        if (!c && req) {
          msg.textContent = t("demo_missing"); msg.hidden = false;
          if (box) box.scrollIntoView({ block: "center" });
          return;
        }
        answers[q.id] = c ? Number(c.value) : null;
      }
    }

    msg.hidden = true;
    btn.disabled = true;
    try {
      const body = { participant_id: S.pid, presentation_id: item.presentation_id, answers };
      const g = gps.get();
      if (g) body.gps = g;
      const res = await api("response", { method: "POST", body });
      if (audio) audio.pause();
      active.clear();
      S.currentStep = (S.completedBeforeCurrent || 0) + item.n_done + 1;
      setProgress("rate_label", { n: item.n_done + 1, total: item.n_total }, {
        current: S.currentStep,
        total: S.totalSteps,
      });
      if (res.done) showEnd(); else loadNextSurvey();
    } catch (e) {
      btn.disabled = false;
      if (e.status === 400 || e.status === 409) {
        msg.textContent = e.message; msg.hidden = false;
      } else {
        showError(e);
      }
    }
  };
}

export function registerSurveyModule(id) {
  S.impl[id] = {
    instructions: loadNextSurvey,
    next: loadNextSurvey,
  };
}
