// Generic renderer for file-based JSON questionnaire modules (kind = "survey").
// Loaded dynamically by app.js for any enabled survey module; no per-module JS is needed.

import { S, t, tx, esc, render, setProgress, api, showEnd } from "./app.js";

const REQ = '<span class="req" aria-hidden="true">*</span>';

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

function showSurvey() {
  const mod = S.module;
  const qs = S.cfg.questions || [];
  const hasReq = qs.some((q) => q.required !== false);
  const introKey = `${mod}_intro`;
  const hasIntro = t(introKey) !== introKey;

  setProgress(`${mod}_title`, {}, { current: S.currentStep, total: S.totalSteps });
  render(`<div class="panel"><h1>${tx(`${mod}_title`)}</h1>
    ${hasIntro ? `<p>${tx(introKey)}</p>` : ""}
    ${hasReq ? `<p class="muted req-legend">${tx("required_legend")}</p>` : ""}
    ${qs.map((q) => renderQuestion(mod, q)).join("")}
    <p class="note" id="msg" hidden></p>
    <div class="actions"><span class="spacer"></span><button class="primary" id="submit">${tx("submit")}</button></div></div>`);

  const msg = document.getElementById("msg");
  const btn = document.getElementById("submit");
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
      await api("response", { method: "POST", body: { participant_id: S.pid, answers } });
      showEnd();
    } catch (e) {
      btn.disabled = false;
      if (e.status === 400 || e.status === 409) {
        msg.textContent = e.message; msg.hidden = false;
      } else {
        throw e;
      }
    }
  };
}

export function registerSurveyModule(id) {
  S.impl[id] = {
    instructions: showSurvey,
    next: showSurvey,
  };
}
