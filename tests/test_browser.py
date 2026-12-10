"""Browser test: a simulated participant goes through the whole questionnaire.

    pip install pytest playwright && playwright install chromium
    pytest tests/test_browser.py

Plays the real pages in headless Chromium (desktop and two phone profiles, English and German) against the PHP built-in
server and a temporary SQLite database, with short synthetic recordings. It checks that every page can be completed, that
the answers arrive in the database, that no page is wider than the screen and that the browser reports no errors.
The tests are skipped if Playwright or its browser is not installed.
"""
from __future__ import annotations

import math
import sqlite3
import struct
import wave

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

KEYS = ["pleasant", "vibrant", "eventful", "chaotic", "annoying", "monotonous", "uneventful", "calm"]
N_CLIPS = 5
CODE = "BRWS-CODE"


def write_wav(path, seconds=2.0, freq=440.0, rate=8000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(3000 * math.sin(2 * math.pi * freq * i / rate))) for i in range(int(seconds * rate))))


def db(env, sql, *a):
    with sqlite3.connect(env["db"]) as c:
        return c.execute(sql, a).fetchall()


def set_setting(env, key, value_json):
    with sqlite3.connect(env["db"]) as c:
        c.execute("DELETE FROM settings WHERE skey = ?", (key,))
        if value_json is not None:
            c.execute("INSERT INTO settings (skey, svalue, updated_at) VALUES (?,?,?)", (key, value_json, "2026-01-01T00:00:00Z"))


@pytest.fixture(scope="module")
def site(env):
    audio = env["base"] / "public" / "audio"
    audio.mkdir(exist_ok=True)
    with sqlite3.connect(env["db"]) as c:
        c.execute("DELETE FROM clip_use"); c.execute("DELETE FROM clips")
        for i in range(1, N_CLIPS + 1):
            name = f"survey_{i:02d}.wav"
            write_wav(audio / name, freq=220 * i)
            c.execute("INSERT INTO clips (clip_id, filename) VALUES (?,?)", (i, name))
            c.execute("INSERT INTO clip_use (clip_id, module_id) VALUES (?, 'paq')", (i,))
    with open(env["priv"] / "access_codes.csv", "a", encoding="utf-8") as f:
        f.write("BRWSCODE,0,,browser\n")
    return env


@pytest.fixture(scope="module")
def pw():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        except Exception as e:                       # browser not installed
            pytest.skip(f"Chromium not available: {e}")
        yield p, b
        b.close()


def new_page(pw, profile):
    p, b = pw
    opts = {"viewport": {"width": 1280, "height": 800}} if profile == "desktop" else p.devices[profile]
    ctx = b.new_context(**opts)
    page = ctx.new_page()
    page.problems = []
    page.on("pageerror", lambda e: page.problems.append(f"page error: {e}"))
    page.on("console", lambda m: m.type == "error" and "favicon" not in m.text and page.problems.append(f"console: {m.text}"))
    page.on("response", lambda r: r.status >= 400 and "favicon" not in r.url and page.problems.append(f"HTTP {r.status}: {r.url}"))
    return ctx, page


def no_overflow(page, where, screens):
    """No horizontal scrolling: the content must be no wider than the device screen (a phone browser widens its layout
    viewport when content is too wide, so window.innerWidth cannot be used for the comparison)."""
    w = page.evaluate("[document.documentElement.scrollWidth, document.body.scrollWidth]")
    screens.append(where)
    assert max(w) <= page.viewport_size["width"] + 1, f"{where}: content is {max(w)} px wide on a {page.viewport_size['width']} px screen"


def run_survey(page, url, ext_id=None):
    """Click through every page. Returns the list of pages seen. ext_id: typed on the identifier page (interface.participant_id = ask)."""
    screens = []
    page.goto(url)
    page.wait_for_selector("#consent")
    no_overflow(page, "welcome", screens)
    page.check("#consent"); page.click("#go")
    if ext_id:
        page.wait_for_selector("#ext_id")
        page.fill("#ext_id", ext_id); page.click("#go")
    page.wait_for_selector("input[name=age_group]")
    no_overflow(page, "demographics", screens)
    for name, val in [("age_group", "25-34"), ("gender", "na"), ("first_language", "en"), ("sound_expertise", "hobby"), ("residence", "city")]:
        page.check(f"input[name={name}][value='{val}']")
    page.check("input[name=site_relation][value=resident]")
    page.check("input[name=participant_type][value=lay]")
    page.click("#go")
    page.wait_for_selector("input[name=device]")
    no_overflow(page, "listening situation", screens)
    page.check("input[name=device][value=headphones]"); page.check("input[name=env][value=quiet]"); page.check("input[name=hear][value=no]"); page.check("input[name=visit_purpose][value=walk]")
    page.click("#go")
    page.wait_for_selector("#play")
    no_overflow(page, "volume", screens)
    page.click("#play")
    page.wait_for_function("!document.getElementById('go').disabled", timeout=15000)
    page.click("#go")
    page.wait_for_selector("ol.muted")
    no_overflow(page, "instructions", screens)
    page.click("#go")
    for n in range(1, 30):
        page.wait_for_selector("#paq, #credits", state="attached", timeout=15000)
        if page.query_selector("#credits"):
            break
        no_overflow(page, f"rating {n}", screens)
        page.click("#play")
        page.wait_for_function("!document.getElementById('submit').disabled", timeout=15000)
        for i, k in enumerate(KEYS):                                     # varied answers (no straightlining)
            page.check(f"input[name={k}][value='{(i * 2 + n) % 5 + 1}']")
        page.check("input[name=paq_noticed_sounds][value=birds]")
        page.check("input[name=paq_comfort][value='3']")
        heading = page.inner_text("h1")
        page.click("#submit")
        page.wait_for_function("(h) => { const e = document.querySelector('h1'); return e && e.textContent !== h; }", arg=heading, timeout=15000)
    else:
        pytest.fail("the questionnaire did not end")
    no_overflow(page, "end", screens)
    return screens


@pytest.mark.parametrize("profile,lang", [("desktop", "en"), ("Pixel 5", "en"), ("iPhone 13", "en"), ("desktop", "de")])
def test_full_questionnaire(site, pw, profile, lang):
    set_setting(site, "device.block_mobile", "false")                     # phones are allowed
    before = db(site, "SELECT COUNT(*) FROM participants")[0][0]
    ctx, page = new_page(pw, profile)
    try:
        screens = run_survey(page, f"{site['url']}/?c={CODE}&lang={lang}")
    except Exception as e:                                                # show what the participant saw
        raise AssertionError(f"{e}\n--- page text ---\n{page.inner_text('body')[:600]}\n--- browser problems ---\n{page.problems}") from None
    finally:
        ctx.close()
    assert page.problems == []
    assert sum(1 for s in screens if s.startswith("rating")) >= N_CLIPS
    assert db(site, "SELECT COUNT(*) FROM participants")[0][0] == before + 1
    pid, status, language = db(site, "SELECT participant_id, stop_reason, language FROM participants ORDER BY started_at DESC LIMIT 1")[0]
    assert status == "completed" and language == lang
    n_pres = db(site, "SELECT COUNT(*) FROM presentations WHERE participant_id=?", pid)[0][0]
    n_rat = db(site, "SELECT COUNT(*) FROM ratings r JOIN presentations p ON p.presentation_id = r.presentation_id WHERE p.participant_id=?", pid)[0][0]
    assert n_pres >= N_CLIPS and n_rat == n_pres                          # one rating (eight items) per presentation
    row = db(site, "SELECT pleasant, calm FROM ratings r JOIN presentations p ON p.presentation_id = r.presentation_id "
                   "WHERE p.participant_id=? AND p.order_index=1", pid)[0]
    assert row == ((0 * 2 + 1) % 5 + 1, (7 * 2 + 1) % 5 + 1)               # the first answers are those the robot clicked


def test_phones_are_blocked_when_switched_on(site, pw):
    set_setting(site, "device.block_mobile", "true")
    ctx, page = new_page(pw, "Pixel 5")
    try:
        page.goto(f"{site['url']}/?c={CODE}")
        page.wait_for_selector(".panel")
        assert page.query_selector("#consent") is None                      # no questionnaire
    finally:
        ctx.close()
        set_setting(site, "device.block_mobile", "false")


def test_invalid_code_and_module_off(site, pw):
    ctx, page = new_page(pw, "desktop")
    try:
        page.goto(f"{site['url']}/?c=WRONGCODE")
        page.wait_for_selector(".panel")
        assert page.query_selector("#consent") is None
        set_setting(site, "modules.enabled", "[]")
        page.goto(f"{site['url']}/?c={CODE}")
        page.wait_for_selector(".panel")
        assert page.query_selector("#consent") is None
    finally:
        ctx.close()
        set_setting(site, "modules.enabled", None)


def test_admin_groups_tab_in_browser(site, pw):
    """Create, edit and delete a group by clicking, as an administrator does. No pop-up dialog may be needed."""
    from conftest import PASSWORD
    ctx, page = new_page(pw, "desktop")
    page.on("dialog", lambda d: d.dismiss())                     # a blocked dialog must not stop anything
    try:
        page.goto(f"{site['url']}/admin.php")
        page.fill("input[name=password]", PASSWORD)
        page.click("button")
        page.goto(f"{site['url']}/admin.php?tab=groups")
        page.fill("input[placeholder^='e.g.']", "Click group")
        page.click("button:has-text('Create link')")
        page.wait_for_selector("text=New group")
        row = page.locator("tr", has=page.locator("input[value='Click group']"))
        row.locator("input[name=name]").fill("Click group 2")
        row.locator("button:has-text('Save')").click()
        page.wait_for_selector("text=saved")
        row = page.locator("tr", has=page.locator("input[value='Click group 2']"))
        row.locator("a:has-text('Delete')").click()
        page.click("button:has-text('Yes, delete')")
        page.wait_for_selector("text=Group deleted")
        assert page.locator("input[value='Click group 2']").count() == 0
        assert "Click group" not in (site["priv"] / "access_codes.csv").read_text()
        # a group with sessions: the confirmation page explains why it cannot be deleted
        if db(site, "SELECT COUNT(*) FROM participants WHERE access_code = ?", CODE.replace("-", ""))[0][0]:
            page.goto(f"{site['url']}/admin.php?tab=groups&delete={CODE.replace('-', '')}")
            page.wait_for_selector("text=Delete group and sessions")
    finally:
        ctx.close()


def test_saved_session_of_another_group_is_not_resumed(site, pw):
    """An unfinished session of one group stays in the browser; the link of another group must start afresh,
    otherwise the second module of the new run would be linked to the old session ("invalid follow-up")."""
    import json
    import urllib.request
    req = urllib.request.Request(f"{site['url']}/api.php?r=session", method="POST", headers={"Content-Type": "application/json"}, data=json.dumps({
        "language": "en", "access_code": CODE, "module": "paq", "listening_device": "headphones", "listening_environment": "quiet",
        "age_group": "25-34", "gender": "na", "first_language": "en", "sound_expertise": "hobby", "residence": "city"}).encode())
    old = json.loads(urllib.request.urlopen(req).read())["participant_id"]
    ctx, page = new_page(pw, "desktop")
    try:
        page.add_init_script(f"localStorage.setItem('paq_pid', '{old}'); localStorage.setItem('paq_person', '{old}');")
        page.goto(f"{site['url']}/?c=OPEN-CODE&lang=en")
        page.wait_for_selector("#consent, #yes", timeout=15000)
        assert page.query_selector("#yes") is None                       # no "continue where you stopped"
        page.goto(f"{site['url']}/?c={CODE}&lang=en")                    # the same group still resumes
        page.wait_for_selector("#yes", timeout=15000)
    finally:
        ctx.close()


def test_progress_bar_structure(site, pw):
    """The visual progress bar is present in the DOM and has the correct structure."""
    ctx, page = new_page(pw, "desktop")
    try:
        page.goto(f"{site['url']}/?c={CODE}&lang=en")
        page.wait_for_selector("#consent")
        page.check("#consent"); page.click("#go")
        page.wait_for_selector("input[name=age_group]")
        for name, val in [("age_group", "25-34"), ("gender", "na"), ("first_language", "en"), ("sound_expertise", "hobby"), ("residence", "city")]:
            page.check(f"input[name={name}][value='{val}']")
        page.check("input[name=site_relation][value=resident]")
        page.check("input[name=participant_type][value=lay]")
        page.click("#go")
        page.wait_for_selector("input[name=device]")
        page.check("input[name=device][value=headphones]"); page.check("input[name=env][value=quiet]"); page.check("input[name=hear][value=no]"); page.check("input[name=visit_purpose][value=walk]")
        page.click("#go")
        page.wait_for_selector("#play")
        page.click("#play")
        page.wait_for_function("!document.getElementById('go').disabled", timeout=15000)
        page.click("#go")
        page.wait_for_selector("ol.muted")
        page.click("#go")

        # At the first rating page, check that progress bar exists and has a width
        page.wait_for_selector("#paq", state="attached", timeout=15000)

        # Check that the full-width progress bar element exists
        full_bar = page.query_selector("#progress-bar-full")
        assert full_bar is not None, "Full-width progress bar element not found"
        
        # Check that progress element has data-progress attribute set
        progress_el = page.query_selector("#progress")
        progress_val = progress_el.get_attribute("data-progress")
        assert progress_val is not None, "Progress bar not initialized"
        assert float(progress_val) >= 0, "Progress bar value is not valid"
        
        # Check that progress bar width is set via inline style
        bar_width = full_bar.get_attribute("style")
        assert "width" in bar_width, "Progress bar width not set"
        
    finally:
        ctx.close()


def test_progress_bar_advances_per_clip(site, pw):
    """Progress bar advances per CLIP (soundscape), not per individual rating step."""
    ctx, page = new_page(pw, "desktop")
    try:
        page.goto(f"{site['url']}/?c={CODE}&lang=en")
        page.wait_for_selector("#consent")
        page.check("#consent"); page.click("#go")
        # Skip identifier and demographics for speed
        page.wait_for_selector("input[name=age_group]")
        for name, val in [("age_group", "25-34"), ("gender", "na"), ("first_language", "en"), ("sound_expertise", "hobby"), ("residence", "city")]:
            page.check(f"input[name={name}][value='{val}']")
        page.check("input[name=site_relation][value=resident]")
        page.check("input[name=participant_type][value=lay]")
        page.click("#go")
        page.wait_for_selector("input[name=device]")
        page.check("input[name=device][value=headphones]"); page.check("input[name=env][value=quiet]"); page.check("input[name=hear][value=no]"); page.check("input[name=visit_purpose][value=walk]")
        page.click("#go")
        page.wait_for_selector("#play")
        page.click("#play")
        page.wait_for_function("!document.getElementById('go').disabled", timeout=15000)
        page.click("#go")
        page.wait_for_selector("ol.muted")
        page.click("#go")
        
        # First clip: check initial progress (should be 0% or small %)
        page.wait_for_selector("#paq", state="attached", timeout=15000)
        progress_el = page.query_selector("#progress")
        initial_progress = float(progress_el.get_attribute("data-progress") or "0")
        assert initial_progress < 20, f"Initial progress {initial_progress}% too high for first clip"
        
        # Complete first clip (play to unlock rating controls, submit, wait for clip 2)
        page.click("#play")
        page.wait_for_function("!document.getElementById('submit').disabled", timeout=15000)
        for i, k in enumerate(KEYS):
            page.check(f"input[name={k}][value='{(i * 2 + 1) % 5 + 1}']")
        page.check("input[name=paq_noticed_sounds][value=birds]")
        page.check("input[name=paq_comfort][value='3']")
        heading = page.inner_text("h1")
        page.click("#submit")
        page.wait_for_function("(h) => { const e = document.querySelector('h1'); return e && e.textContent !== h; }", arg=heading, timeout=15000)
        
        # Second clip: progress should have advanced
        page.wait_for_selector("#paq", state="attached", timeout=15000)
        progress_el = page.query_selector("#progress")
        progress_after_clip1 = float(progress_el.get_attribute("data-progress") or "0")
        # With N_CLIPS=5 (+1 repeat = 6 total), after clip 1 we are at ~16.7%-20%
        assert progress_after_clip1 >= 15, f"Progress {progress_after_clip1}% too low after clip 1"
        assert progress_after_clip1 <= 30, f"Progress {progress_after_clip1}% too high after clip 1"
        
        # Complete second clip
        page.click("#play")
        page.wait_for_function("!document.getElementById('submit').disabled", timeout=15000)
        for i, k in enumerate(KEYS):
            page.check(f"input[name={k}][value='{(i * 2 + 2) % 5 + 1}']")
        page.check("input[name=paq_noticed_sounds][value=birds]")
        page.check("input[name=paq_comfort][value='3']")
        heading = page.inner_text("h1")
        page.click("#submit")
        page.wait_for_function("(h) => { const e = document.querySelector('h1'); return e && e.textContent !== h; }", arg=heading, timeout=15000)
        
        # Third clip: progress should advance further
        page.wait_for_selector("#paq", state="attached", timeout=15000)
        progress_el = page.query_selector("#progress")
        progress_after_clip2 = float(progress_el.get_attribute("data-progress") or "0")
        # With N_CLIPS=5 (+1 repeat = 6 total), after clip 2 we are at ~33.3%-40%
        assert progress_after_clip2 >= 30, f"Progress {progress_after_clip2}% too low after clip 2"
        assert progress_after_clip2 <= 50, f"Progress {progress_after_clip2}% too high after clip 2"
        
        # Verify progress is increasing
        assert progress_after_clip2 > progress_after_clip1 > initial_progress, \
            f"Progress not increasing: {initial_progress}% -> {progress_after_clip1}% -> {progress_after_clip2}%"
        
    finally:
        ctx.close()
