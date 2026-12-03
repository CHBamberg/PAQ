"""Browser integration test: generic JSON questionnaire renderer (single, multiple, scale, text) and multi-module flow."""
from __future__ import annotations

import math
import sqlite3
import struct
import wave

import pytest

sync_api = pytest.importorskip("playwright.sync_api")


def set_setting(env, key, value_json):
    with sqlite3.connect(env["db"]) as c:
        c.execute("DELETE FROM settings WHERE skey = ?", (key,))
        c.execute("INSERT INTO settings (skey, svalue, updated_at) VALUES (?,?,?)", (key, value_json, "2026-01-01T00:00:00Z"))


def db(env, sql, *a):
    with sqlite3.connect(env["db"]) as c:
        return c.execute(sql, a).fetchall()


@pytest.fixture(scope="module")
def pw():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as e:
            pytest.skip(f"Chromium not available: {e}")
        yield p, b
        b.close()


def new_page(pw):
    _, b = pw
    ctx = b.new_context(viewport={"width": 1280, "height": 800})
    page = ctx.new_page()
    page.problems = []
    page.on("pageerror", lambda e: page.problems.append(f"page error: {e}"))
    page.on("console", lambda m: m.type == "error" and "favicon" not in m.text and page.problems.append(f"console: {m.text}"))
    page.on("response", lambda r: r.status >= 400 and "favicon" not in r.url and page.problems.append(f"HTTP {r.status}: {r.url}"))
    return ctx, page


def test_example_survey_browser_flow_and_language_switch(env, pw):
    """Survey module renders all 4 question types, validates required fields, switches language in place, and saves."""
    set_setting(env, "device.block_mobile", "false")
    set_setting(env, "modules.enabled", '["example_survey"]')

    ctx, page = new_page(pw)
    try:
        page.goto(f"{env['url']}/?c=TSTGCODE&lang=en")
        page.wait_for_selector("#consent")
        page.check("#consent"); page.click("#go")

        page.wait_for_selector("input[name=age_group]")
        for name, val in [("age_group", "25-34"), ("gender", "na"), ("first_language", "en"),
                          ("sound_expertise", "hobby"), ("residence", "city"),
                          ("site_relation", "resident"), ("participant_type", "lay")]:
            page.check(f"input[name={name}][value='{val}']")
        page.click("#go")

        page.wait_for_selector("input[name=device]")
        page.check("input[name=device][value=headphones]")
        page.check("input[name=env][value=quiet]")
        page.click("#go")

        # Survey renders directly (no volume page!)
        page.wait_for_selector("input[name=sq_visit_purpose]")
        assert page.locator("h1").inner_text().strip() == "Short Context Questionnaire"

        # Submitting empty blocks with error message
        page.click("#submit")
        assert not page.locator("#msg").is_hidden()

        # Fill single, multiple, scale; leave optional text empty
        page.check("input[name=sq_visit_purpose][value=rest]")
        page.check("input[name=sq_noticed_sounds][value=birds]")
        page.check("input[name=sq_noticed_sounds][value=water]")
        page.check("input[name=sq_comfort][value='4']")

        # Switch language to German in place and verify answers remain checked
        page.click("#lang-switch button[data-lang=de]")
        assert page.locator("h1").inner_text().strip() == "Kurzer Kontext-Fragebogen"
        assert page.locator("input[name=sq_visit_purpose][value=rest]").is_checked()
        assert page.locator("input[name=sq_noticed_sounds][value=birds]").is_checked()

        page.fill("#sq-notes", "Sehr angenehm")
        page.click("#submit")

        page.wait_for_function("document.querySelector('h1') && /thank|dank/i.test(document.querySelector('h1').textContent)", timeout=10000)

        rows = db(env, "SELECT question_id, answer_text FROM survey_answers ORDER BY answer_id")
        got = dict(rows)
        assert got["visit_purpose"] == "rest"
        assert got["noticed_sounds"] == '["birds","water"]'
        assert got["comfort"] == "4"
        assert got["notes"] == "Sehr angenehm"
        assert page.problems == []
    finally:
        ctx.close()


def test_paq_then_survey_and_resume_in_browser(env, pw):
    """Multi-module flow (PAQ -> example_survey) and resume on reload before submitting survey."""
    audio = env["base"] / "public" / "audio"
    audio.mkdir(exist_ok=True)
    with wave.open(str(audio / "q_01.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
        w.writeframes(b"".join(struct.pack("<h", int(3000 * math.sin(2 * math.pi * 440 * i / 8000))) for i in range(16000)))
    with sqlite3.connect(env["db"]) as c:
        c.execute("DELETE FROM clip_use"); c.execute("DELETE FROM clips")
        c.execute("INSERT INTO clips (clip_id, filename) VALUES (1, 'q_01.wav')")
        c.execute("INSERT INTO clip_use (clip_id, module_id) VALUES (1, 'paq')")
    set_setting(env, "device.block_mobile", "false")
    set_setting(env, "attention.enabled", "false")
    set_setting(env, "stimuli.clips_per_participant", "1")
    set_setting(env, "modules.enabled", '["paq", "example_survey"]')

    ctx, page = new_page(pw)
    try:
        page.goto(f"{env['url']}/?c=TSTGCODE&lang=en")
        page.wait_for_selector("#consent")
        page.check("#consent"); page.click("#go")

        page.wait_for_selector("input[name=age_group]")
        for name, val in [("age_group", "25-34"), ("gender", "na"), ("first_language", "en"),
                          ("sound_expertise", "hobby"), ("residence", "city"),
                          ("site_relation", "resident"), ("participant_type", "lay")]:
            page.check(f"input[name={name}][value='{val}']")
        page.click("#go")

        page.wait_for_selector("input[name=device]")
        page.check("input[name=device][value=headphones]")
        page.check("input[name=env][value=quiet]")
        page.click("#go")

        page.wait_for_selector("#play")
        page.click("#play")
        page.wait_for_function("!document.getElementById('go').disabled", timeout=15000)
        page.click("#go")
        page.wait_for_selector("ol.muted")
        page.click("#go")

        # Complete 1 PAQ clip
        page.wait_for_selector("#paq")
        for k in ["pleasant", "vibrant", "eventful", "chaotic", "annoying", "monotonous", "uneventful", "calm"]:
            page.check(f"input[name={k}][value='3']")
        page.click("#submit")

        # Part 2 of 2 -> Continue -> Survey page
        page.wait_for_selector(".panel.part", timeout=10000)
        page.click("#go")
        page.wait_for_selector("input[name=sq_visit_purpose]")

        # Reload mid-survey -> Resume -> returns to Survey page
        page.reload()
        page.wait_for_selector("#yes")
        page.click("#yes")
        page.wait_for_selector("input[name=sq_visit_purpose]")

        page.check("input[name=sq_visit_purpose][value=commute]")
        page.check("input[name=sq_noticed_sounds][value=traffic]")
        page.check("input[name=sq_comfort][value='2']")
        page.click("#submit")
        page.wait_for_function("document.querySelector('h1') && /thank|dank/i.test(document.querySelector('h1').textContent)", timeout=10000)
        assert page.problems == []
    finally:
        ctx.close()


def test_survey_then_paq_preserves_metadata_and_runs_volume(env, pw):
    """Reverse direction (example_survey -> paq): preserves demographics/ISO metadata and runs volume page before PAQ."""
    audio = env["base"] / "public" / "audio"
    audio.mkdir(exist_ok=True)
    with wave.open(str(audio / "q_01.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
        w.writeframes(b"".join(struct.pack("<h", int(3000 * math.sin(2 * math.pi * 440 * i / 8000))) for i in range(16000)))
    with sqlite3.connect(env["db"]) as c:
        c.execute("DELETE FROM clip_use"); c.execute("DELETE FROM clips")
        c.execute("INSERT INTO clips (clip_id, filename) VALUES (1, 'q_01.wav')")
        c.execute("INSERT INTO clip_use (clip_id, module_id) VALUES (1, 'paq')")
    set_setting(env, "device.block_mobile", "false")
    set_setting(env, "attention.enabled", "false")
    set_setting(env, "stimuli.clips_per_participant", "1")
    set_setting(env, "modules.enabled", '["example_survey", "paq"]')

    ctx, page = new_page(pw)
    try:
        page.goto(f"{env['url']}/?c=TSTGCODE&lang=en")
        page.wait_for_selector("#consent")
        page.check("#consent"); page.click("#go")

        page.wait_for_selector("input[name=age_group]")
        for name, val in [("age_group", "35-44"), ("gender", "female"), ("first_language", "en"),
                          ("sound_expertise", "hobby"), ("residence", "town"),
                          ("site_relation", "visitor"), ("participant_type", "expert")]:
            page.check(f"input[name={name}][value='{val}']")
        page.click("#go")

        page.wait_for_selector("input[name=device]")
        page.check("input[name=device][value=headphones]")
        page.check("input[name=env][value=quiet]")
        page.click("#go")

        # Part 1: Survey (no volume page yet)
        page.wait_for_selector("input[name=sq_visit_purpose]")
        page.check("input[name=sq_visit_purpose][value=walk]")
        page.check("input[name=sq_noticed_sounds][value=birds]")
        page.check("input[name=sq_comfort][value='5']")
        page.click("#submit")

        # Part 2: PAQ -> Continue -> Volume page must appear!
        page.wait_for_selector(".panel.part", timeout=10000)
        page.click("#go")
        page.wait_for_selector("#play")
        page.click("#play")
        page.wait_for_function("!document.getElementById('go').disabled", timeout=15000)
        page.click("#go")

        page.wait_for_selector("ol.muted")
        page.click("#go")
        page.wait_for_selector("#paq")
        for k in ["pleasant", "vibrant", "eventful", "chaotic", "annoying", "monotonous", "uneventful", "calm"]:
            page.check(f"input[name={k}][value='4']")
        page.click("#submit")

        page.wait_for_function("document.querySelector('h1') && /thank|dank/i.test(document.querySelector('h1').textContent)", timeout=10000)

        srow = db(env, "SELECT participant_id, age_group, site_relation, participant_type, environment_source, study_type FROM survey_sessions ORDER BY started_at DESC LIMIT 1")[0]
        prow = db(env, "SELECT person_id, age_group, site_relation, participant_type FROM participants ORDER BY started_at DESC LIMIT 1")[0]
        assert srow[1:] == ("35-44", "visitor", "expert", "recorded", "laboratory")
        assert prow[0] == srow[0] and prow[1:] == ("35-44", "visitor", "expert")
        assert page.problems == []
    finally:
        ctx.close()
