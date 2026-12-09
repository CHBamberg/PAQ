"""Browser regression tests for production feedback bugs (redesigned PAQ context & progress bar):
1) Optional notes in PAQ (never focused, focused blank, whitespace, typed UTF-8/quotes/newlines)
2) Progress bar accuracy for 3-clip group PAQ, soundwalk, multimodule + reload/resume, and attention repeats
"""
from __future__ import annotations

import json
import re
import sqlite3
import urllib.parse
import urllib.request

from playwright.sync_api import sync_playwright

from test_questionnaires import admin, set_setting


def _create_group_with_clips(op, env, name: str, n_clips: int) -> str:
    html = op.open(f"{env['url']}/admin.php?tab=groups").read().decode()
    op.open(urllib.request.Request(f"{env['url']}/admin.php?tab=groups", data=urllib.parse.urlencode({
        "csrf": csrf_token(html), "action": "add_group", "name": name, "max": "0", "until": "", "test": "1",
    }).encode())).read()
    rep = op.open(f"{env['url']}/report.php").read().decode()
    d = json.loads(re.search(r"const D = (\{.*?\});", rep, re.S).group(1))
    code = next(c["code"] for c in d["codes"] if c["group"] == name)
    with sqlite3.connect(env["db"]) as c:
        files = [r[0] for r in c.execute("SELECT filename FROM clips ORDER BY clip_id LIMIT ?", (n_clips,)).fetchall()]
    assert len(files) == n_clips, files
    html2 = op.open(f"{env['url']}/admin.php?tab=groups&code={urllib.parse.quote(code)}").read().decode()
    data = [("csrf", csrf_token(html2)), ("action", "group_clips"), ("code", code), ("cmode[paq]", "own")]
    for f in files:
        data.append(("gclip[paq][]", f))
    op.open(urllib.request.Request(f"{env['url']}/admin.php?tab=groups&code={urllib.parse.quote(code)}", data=urllib.parse.urlencode(data).encode())).read()
    return code


def csrf_token(html: str) -> str:
    m = re.search(r'name="csrf" value="([^"]+)"', html)
    assert m, "csrf token not found"
    return m.group(1)


def _fill_paq(page, notes: str | None = None):
    page.wait_for_function("document.querySelector('#paq') && document.querySelectorAll('#paq input:checked').length === 0")
    for k in ["pleasant", "chaotic", "vibrant", "uneventful", "calm", "annoying", "eventful", "monotonous"]:
        page.check(f"input[name='{k}'][value='4']")
    page.check("input[name='paq_noticed_sounds'][value='birds']")
    page.check("input[name='paq_comfort'][value='4']")
    if notes is not None:
        page.focus("#paq-notes")
        if notes:
            page.type("#paq-notes", notes)


def test_optional_notes_focus_blank_and_typed_in_browser(env):
    """Focusing/typing/leaving blank in PAQ optional notes works without blocking submission."""
    set_setting(env, "modules.enabled", ["paq"])
    set_setting(env, "soundwalk.mode", "soundwalk")
    set_setting(env, "stimuli.clips_per_participant", 1)
    set_setting(env, "attention.enabled", False)
    set_setting(env, "interface.demographics", False)
    set_setting(env, "interface.listening_situation", False)

    cases = [
        ("never_focused", None),
        ("focused_blank", ""),
        ("focused_whitespace", "   \n  "),
        ("focused_typed", "Vögel und Verkehr\n\"Test\" äöüß"),
    ]
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for mode, text in cases:
            ctx = browser.new_context()
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(f"{env['url']}/?c=TSTGCODE&lang=en")
            page.wait_for_selector("#consent")
            page.check("#consent")
            page.click("#go")
            page.wait_for_selector("#go")
            page.click("#go")
            pid = page.evaluate("localStorage.getItem('paq_pid')")
            _fill_paq(page, text)
            page.click("#submit")
            page.wait_for_function("document.body.innerText.includes('Thank you')", timeout=5000)
            assert not errors, (mode, errors)

            with sqlite3.connect(env["db"]) as c:
                val = c.execute(
                    """SELECT r.notes FROM ratings r JOIN presentations p ON p.presentation_id = r.presentation_id
                       WHERE p.participant_id = ?""",
                    (pid,),
                ).fetchone()[0]
            if text is None or text.strip() == "":
                assert val is None, (mode, val)
            else:
                assert val == text.strip(), (mode, val)
            ctx.close()
        browser.close()


def test_progress_bar_3_clips_soundwalk_multimodule_resume_and_repeats(env):
    """Progress bar is accurate for 3-clip group PAQ (clip & soundwalk), multimodule + reload/resume, and attention repeats."""
    op = admin(env)
    set_setting(env, "modules.enabled", ["paq"])
    g3 = _create_group_with_clips(op, env, "ThreeClipGroup", 3)
    set_setting(env, "stimuli.clips_per_participant", 0)
    set_setting(env, "attention.enabled", False)
    set_setting(env, "interface.demographics", False)
    set_setting(env, "interface.listening_situation", False)

    # 1. Clip mode: PAQ alone (3 group clips -> 33%, 67%, 100%)
    import math, struct
    sr = 8000
    samples = b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / sr))) for i in range(int(sr * 0.3)))
    wav = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + len(samples), b"WAVE", b"fmt ", 16, 1, 1, sr, sr * 2, 2, 16, b"data", len(samples)) + samples
    with sqlite3.connect(env["db"]) as c:
        for fn in c.execute("SELECT filename FROM clips").fetchall():
            (env["base"] / "public" / "audio" / fn[0]).write_bytes(wav)
    set_setting(env, "soundwalk.mode", "clip")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(f"{env['url']}/?c={g3}&lang=en")
        page.wait_for_selector("#consent")
        page.check("#consent")
        page.click("#go")
        page.wait_for_selector("#play")  # volume calibration
        page.click("#play")
        page.wait_for_selector("#go:not([disabled])")
        page.click("#go")
        page.wait_for_selector("#go")
        page.click("#go")
        pcts = []
        for idx in range(3):
            _fill_paq(page)
            page.click("#submit")
            if idx < 2:
                page.wait_for_function("document.querySelector('#paq') && document.querySelectorAll('#paq input:checked').length === 0")
                pcts.append(page.locator("#progress").inner_text())
        page.wait_for_function("document.body.innerText.includes('Thank you')", timeout=5000)
        assert pcts == ["33%", "67%"], pcts
        browser.close()

    # 2. Soundwalk mode: PAQ alone (3 group places -> 33%, 67%, 100%)
    set_setting(env, "soundwalk.mode", "soundwalk")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(f"{env['url']}/?c={g3}&lang=en")
        page.wait_for_selector("#consent")
        page.check("#consent")
        page.click("#go")
        page.wait_for_selector("#go")
        page.click("#go")
        pcts = []
        for idx in range(3):
            _fill_paq(page)
            page.click("#submit")
            if idx < 2:
                page.wait_for_function("document.querySelector('#paq') && document.querySelectorAll('#paq input:checked').length === 0")
                pcts.append(page.locator("#progress").inner_text())
        page.wait_for_function("document.body.innerText.includes('Thank you')", timeout=5000)
        assert pcts == ["33%", "67%"], pcts
        browser.close()

    # 3. Multimodule (custom standalone survey + PAQ 3 clips -> 25%, 50%, 75%) + reload/resume mid-PAQ
    mod_dir = env["priv"] / "modules" / "custom_prog_survey"
    (mod_dir / "texts").mkdir(parents=True, exist_ok=True)
    (mod_dir / "module.json").write_text(json.dumps({
        "id": "custom_prog_survey", "name": "Prog Survey", "short_name": "Prog",
        "kind": "survey", "status": "ready", "default_enabled": False, "order": 10,
        "content": ["texts"], "questions": [{"id": "q1", "type": "text", "required": True, "max_length": 50}],
    }), encoding="utf-8")
    (mod_dir / "texts" / "en.json").write_text(json.dumps({
        "custom_prog_survey_title": "Prog Survey", "custom_prog_survey_q_q1": "Q1?",
    }), encoding="utf-8")
    set_setting(env, "modules.enabled", ["custom_prog_survey", "paq"])
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(f"{env['url']}/?c={g3}&lang=en")
        page.wait_for_selector("#consent")
        page.check("#consent")
        page.click("#go")
        page.wait_for_selector("#survey-form")
        page.fill("#sq-q1", "ok")
        page.click("#submit")

        page.wait_for_selector(".panel.part #go")
        page.click(".panel.part #go")
        page.wait_for_selector("#go")
        page.click("#go")

        pcts = []
        _fill_paq(page)
        page.click("#submit")
        page.wait_for_function("document.querySelector('#paq') && document.querySelectorAll('#paq input:checked').length === 0")
        pcts.append(page.locator("#progress").inner_text())

        # Reload mid-PAQ and resume
        page.reload()
        page.wait_for_selector("#yes")
        page.click("#yes")
        _fill_paq(page)
        page.click("#submit")
        page.wait_for_function("document.querySelector('#paq') && document.querySelectorAll('#paq input:checked').length === 0")
        pcts.append(page.locator("#progress").inner_text())

        _fill_paq(page)
        page.click("#submit")
        page.wait_for_function("document.body.innerText.includes('Thank you')", timeout=5000)
        assert pcts == ["50%", "75%"], pcts
        browser.close()

    # 4. Attention repeats (2 clips + 1 repeat = 3 presentations -> 33%, 67%, 100%)
    set_setting(env, "modules.enabled", ["paq"])
    set_setting(env, "stimuli.clips_per_participant", 2)
    set_setting(env, "attention.enabled", True)
    set_setting(env, "attention.repeats", 1)
    set_setting(env, "attention.min_gap", 1)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(f"{env['url']}/?c=TSTGCODE&lang=en")
        page.wait_for_selector("#consent")
        page.check("#consent")
        page.click("#go")
        page.wait_for_selector("#go")
        page.click("#go")
        pcts = []
        for idx in range(3):
            _fill_paq(page)
            page.click("#submit")
            if idx < 2:
                page.wait_for_function("document.querySelector('#paq') && document.querySelectorAll('#paq input:checked').length === 0")
                pcts.append(page.locator("#progress").inner_text())
        page.wait_for_function("document.body.innerText.includes('Thank you')", timeout=5000)
        assert pcts == ["33%", "67%"], pcts
        browser.close()
