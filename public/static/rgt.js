// Repertory grid module: the steps after the volume page (instructions, triads, interviewer panel).
// Loaded by app.js when the link runs the RGT module. The welcome, demographics, listening situation and
// volume pages are those of app.js; this file replaces what follows.

import { S, t, tx, esc, setText, render, showError, setProgress, api, active, audioFailed, showEnd, isSoundwalkMode } from "./app.js";
import { preload, embedPoles } from "./embedder.js";

const app = document.getElementById("app");
const N_PROMPTS = 6;

S.impl.rgt = {
  afterConsent: () => {
    if (S.cfg.similarity && S.cfg.similarity.backend === "embedding") preload(S.cfg.similarity.model);   // load the model while the participant reads
  },
  instructions: showInstructions,
  next: loadNext,
};

function showInstructions() {
  render(`<div class="panel"><h1>${tx("instr_title")}</h1><p>${tx("instr_text")}</p>
    <p class="example">${tx("instr_example")}</p>
    <div class="actions"><button class="primary" id="go">${tx("start")}</button></div></div>`);
  document.getElementById("go").onclick = () => loadNext();
}

async function loadNext() {
  render(`<p class="muted"><span class="spinner"></span>${tx("loading")}</p>`);
  try {
    const res = await api("next", { query: { pid: S.pid } });
    if (res.done) return showEnd();
    showTriad(res.triad);
  } catch (e) { showError(e); }
}

function showTriad(triad) {
  const shownAt = performance.now();
  const L = S.cfg.labels;
  const sw = isSoundwalkMode() || triad.soundwalk_mode === "soundwalk";
  setProgress("triad_label", { n: triad.n_done + 1 });
  render(`<h1>${tx("triad_label", { n: triad.n_done + 1 })}</h1>
    <p>${tx("prompt")}</p>
    <div class="clips">
      ${triad.clips.map((c) => sw ? `
        <div class="clip" data-pos="${c.position}">
          <div class="letter">${c.position}</div>
          <div class="location-label">${esc(c.label || c.position)}</div>
          <button class="selbtn">${tx("select")}</button>
        </div>` : `
        <div class="clip" data-pos="${c.position}">
          <div class="letter">${c.position}</div>
          <button class="playbtn">${tx("play")}</button>
          <div class="bar"><span></span></div>
          <div class="status"></div>
          <button class="selbtn" disabled>${tx("select")}</button>
        </div>`).join("")}
    </div>
    ${sw ? "" : `<p class="note" id="listen">${tx("listen_first")}</p>`}
    <p class="note" id="leftnote" hidden></p>
    <div class="panel" id="form" hidden>
      <div class="labels">
        <label class="block" for="sim" id="sim-label"></label>
        <input type="text" id="sim" maxlength="${L.max_chars}" autocomplete="off" data-i18n-ph="label_placeholder" placeholder="${esc(t("label_placeholder"))}">
        <label class="block" for="con" id="con-label"></label>
        <input type="text" id="con" maxlength="${L.max_chars}" autocomplete="off" data-i18n-ph="label_placeholder" placeholder="${esc(t("label_placeholder"))}">
      </div>
      ${S.cfg.interface.thinking_prompts ? `<div class="ideas">
        <button type="button" class="linkbtn" id="idea">${tx("need_idea")}</button>
        <ol class="idea-list" id="idea-list"></ol></div>` : ""}
      <p class="note" id="msg" hidden></p>
    </div>
    <div class="actions">
      <button class="primary" id="submit" disabled>${tx("submit")}</button>
      <span class="spacer"></span>
      <button id="nodiff" hidden>${tx("no_difference")}</button>
    </div>`);

  const players = {};
  const heard = new Set();
  const selected = [];
  const hints = [];
  active.clear();
  let allHeardAt = null;                       // when the third clip was heard to the end
  const delayMs = 1000 * (S.cfg.interface.no_difference_delay_s || 0);
  const nodiffTimer = setInterval(() => {
    const btn = document.getElementById("nodiff");
    if (!btn) return clearInterval(nodiffTimer);        // the screen has changed
    if (allHeardAt !== null && performance.now() - allHeardAt >= delayMs) { btn.hidden = false; clearInterval(nodiffTimer); }
  }, 1000);

  const logEvent = (pos, event) => api("play", { method: "POST", body: {
    participant_id: S.pid, triad_id: triad.triad_id, position: pos, event,
    at_ms: Math.round(performance.now() - shownAt),
  } });
  const pauseOthers = (except) => {
    for (const [pos, p] of Object.entries(players)) if (pos !== except && !p.audio.paused) p.audio.pause();
  };

  const updateState = () => {
    const allHeard = sw || !S.cfg.require_full_play || heard.size === 3;
    const listenEl = document.getElementById("listen");
    if (listenEl) listenEl.hidden = allHeard;
    app.querySelectorAll(".selbtn").forEach((b) => { b.disabled = !allHeard; });
    if (allHeard && allHeardAt === null) allHeardAt = performance.now();
    if (allHeard && delayMs === 0) document.getElementById("nodiff").hidden = false;
    const ready = allHeard && selected.length === 2;
    document.getElementById("form").hidden = !ready;
    document.getElementById("submit").disabled = !ready;
    if (ready) {
      const odd = ["A", "B", "C"].find((p) => !selected.includes(p));
      const [a, b] = [...selected].sort();
      setText(document.getElementById("sim-label"), "sim_label", { a, b });
      setText(document.getElementById("con-label"), "con_label", { c: odd });
    }
    app.querySelectorAll(".clip").forEach((el) => {
      const sel = selected.includes(el.dataset.pos);
      el.classList.toggle("selected", sel);
      setText(el.querySelector(".selbtn"), sel ? "selected" : "select");
      el.querySelector(".selbtn").setAttribute("aria-pressed", sel ? "true" : "false");
    });
  };

  app.querySelectorAll(".clip").forEach((el) => {
    const pos = el.dataset.pos;
    const clip = triad.clips.find((c) => c.position === pos);
    if (!sw) {
      const audio = new Audio(clip.url);
      audio.preload = "auto";
      const btn = el.querySelector(".playbtn");
      const bar = el.querySelector(".bar > span");
      const status = el.querySelector(".status");
      players[pos] = { audio };
      active.add(audio);
      const failed = () => { setText(status, "audio_error"); status.classList.add("err"); };
      audio.onerror = failed;
      btn.onclick = () => {
        document.getElementById("leftnote").hidden = true;
        if (audio.paused) { pauseOthers(pos); audio.play().catch(failed); } else audio.pause();
      };
      audio.onplay = () => { setText(btn, "pause"); logEvent(pos, "play").catch(() => {}); };
      audio.onpause = () => {
        setText(btn, "play");
        if (!audio.ended) logEvent(pos, "pause").catch(() => {});
      };
      audio.ontimeupdate = () => {
        if (audio.duration) bar.style.width = `${(100 * audio.currentTime) / audio.duration}%`;
      };
      audio.onended = async () => {
        setText(btn, "play");
        try { await logEvent(pos, "ended"); } catch (e) { return showError(e); }
        heard.add(pos);
        setText(status, "heard_ok");
        status.classList.add("ok");
        if (!S.cfg.allow_replay) btn.disabled = true;
        updateState();
      };
    }
    el.querySelector(".selbtn").onclick = () => {
      const i = selected.indexOf(pos);
      if (i >= 0) selected.splice(i, 1);
      else { if (selected.length === 2) selected.shift(); selected.push(pos); }
      updateState();
    };
  });
  if (sw) updateState();

  const send = async (payload, poles) => {
    Object.values(players).forEach((p) => p.audio.pause());
    document.getElementById("submit").disabled = true;
    document.getElementById("nodiff").disabled = true;
    clearInterval(nodiffTimer);
    render(`<p class="muted"><span class="spinner"></span>${tx("saving")}</p>`);
    try {
      const res = await api("response", { method: "POST", body: {
        participant_id: S.pid, triad_id: triad.triad_id, rt_ms: Math.round(performance.now() - shownAt),
        language: S.lang, ...payload,
      } });
      if (S.mode === "interviewer" && res.construct_id) return showInterviewerPanel(res, poles);
      if (res.done) return showEnd();
      loadNext();
    } catch (e) {
      if (e.status === 400 || e.status === 409) {
        // the server refused the answer (e.g. a clip not played to the end): show the reason and let the person retry
        showTriad(triad);
        const m = document.getElementById("msg");
        if (m) { m.textContent = e.message; m.hidden = false; document.getElementById("form").hidden = false; }
      } else showError(e);
    }
  };

  document.getElementById("submit").onclick = async () => {
    const sim = document.getElementById("sim").value.trim();
    const con = document.getElementById("con").value.trim();
    const words = (s) => s.split(/\s+/).filter(Boolean).length;
    const msg = (key) => { const m = document.getElementById("msg"); setText(m, key); m.hidden = false; };
    if (words(sim) < L.min_words || words(con) < L.min_words) return msg("too_short");
    if (L.max_words && (words(sim) > L.max_words || words(con) > L.max_words)) return msg("too_long");
    let embedding = null;
    if (S.cfg.similarity.backend === "embedding") {
      const b = document.getElementById("submit");
      b.disabled = true;
      b.innerHTML = `<span class="spinner"></span>${tx("saving")}`;
      embedding = await embedPoles(sim, con, S.cfg.similarity.model, S.cfg.similarity.wait_s);
    }
    send({ pair: [...selected], similarity_pole: sim, contrast_pole: con, no_difference: false, embedding, hints_shown: hints },
         { sim, con });
  };
  document.getElementById("nodiff").onclick = () => send({ no_difference: true, hints_shown: hints }, null);

  // thinking prompts: all shown at once; if they were opened, their numbers are saved with the answer
  const ideaBtn = document.getElementById("idea");
  if (ideaBtn) {
    const list = document.getElementById("idea-list");
    list.innerHTML = Array.from({ length: N_PROMPTS }, (_, i) =>
      `<li><strong>${tx(`prompt_title_${i + 1}`)}</strong><br>${tx(`prompt_${i + 1}`)}</li>`).join("");
    list.hidden = true;
    ideaBtn.setAttribute("aria-expanded", "false");
    ideaBtn.onclick = () => {
      list.hidden = !list.hidden;
      ideaBtn.setAttribute("aria-expanded", String(!list.hidden));
      setText(ideaBtn, list.hidden ? "need_idea" : "hide_ideas");
      if (!list.hidden && !hints.length) hints.push(...Array.from({ length: N_PROMPTS }, (_, i) => i + 1));
    };
  }
  updateState();
}

// ------------------------------------------------------------------ interviewer panel

/** After each answer the interviewer can ask follow-up questions and judge whether the construct is new. */
function showInterviewerPanel(res, poles) {
  const qs = [1, 2, 3].map((i) => `<li>${tx(`iv_q_${i}`)}</li>`).join("");
  const earlier = (res.earlier_constructs || []).map((c) =>
    `<option value="${c.construct_id}">${esc(c.similarity_pole)} ↔ ${esc(c.contrast_pole)}</option>`).join("");
  render(`<div class="panel iv"><h1>${tx("iv_title")}</h1>
    <p class="muted">${tx("iv_answer")}:</p>
    <p class="answer">${esc(poles.sim)} ↔ ${esc(poles.con)}</p>
    <p class="muted">${tx("iv_questions")}</p><ul id="iv-questions">${qs}</ul>
    <label class="block" for="rs">${tx("iv_rev_sim")}</label><input type="text" id="rs" maxlength="300">
    <label class="block" for="rc">${tx("iv_rev_con")}</label><input type="text" id="rc" maxlength="300">
    <label class="block">${tx("iv_judgement")}</label>
    <div class="radios">
      <label><input type="radio" name="j" value="new"> ${tx("iv_new")}</label>
      ${earlier ? `<label><input type="radio" name="j" value="same"> ${tx("iv_same")}</label>` : ""}
    </div>
    ${earlier ? `<select id="same" disabled>${earlier}</select>` : ""}
    <label class="block" for="note">${tx("iv_note")}</label><textarea id="note" rows="2" maxlength="2000"></textarea>
    <p class="note" id="msg" hidden></p>
    <div class="actions"><button class="primary" id="go">${tx("iv_continue")}</button></div></div>`);
  const sameSel = document.getElementById("same");
  app.querySelectorAll("input[name=j]").forEach((r) => {
    r.onchange = () => { if (sameSel) sameSel.disabled = r.value !== "same" || !r.checked; };
  });
  document.getElementById("go").onclick = async (ev) => {
    const j = app.querySelector("input[name=j]:checked");
    if (!j) { const m = document.getElementById("msg"); setText(m, "iv_choose"); m.hidden = false; return; }
    ev.currentTarget.disabled = true;
    try {
      await api("judgement", { method: "POST", body: {
        participant_id: S.pid, construct_id: res.construct_id, judged_new: j.value === "new",
        same_as: j.value === "same" && sameSel ? Number(sameSel.value) : null,
        revised_similarity_pole: document.getElementById("rs").value,
        revised_contrast_pole: document.getElementById("rc").value,
        note: document.getElementById("note").value,
      } });
      if (res.done) showEnd(); else loadNext();
    } catch (e) { showError(e); }
  };
}
