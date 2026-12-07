"""Browser integration test: recording-based JSON questionnaire renderer and multi-module flow."""
from __future__ import annotations

import math
import sqlite3
import struct
import wave

import pytest

sync_api = pytest.importorskip("playwright.sync_api")


def write_wav(path, seconds=1.5, freq=440.0, rate=8000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(3000 * math.sin(2 * math.pi * freq * i / rate))) for i in range(int(seconds * rate))))


def setup_clips(env, modules, n=1):
    audio = env["base"] / "public" / "audio"
    audio.mkdir(exist_ok=True)
    with sqlite3.connect(env["db"]) as c:
        c.execute("DELETE FROM clip_use"); c.execute("DELETE FROM clips")
        for i in range(1, n + 1):
            name = f"q_{i:02d}.wav"
            write_wav(audio / name, freq=220 * i)
            c.execute("INSERT INTO clips (clip_id, filename) VALUES (?, ?)", (i, name))
            for m in modules:
                c.execute("INSERT INTO clip_use (clip_id, module_id) VALUES (?, ?)", (i, m))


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
            b = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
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


def fill_intro_and_volume(page, url):
    page.goto(url)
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


def test_example_survey_browser_flow_and_language_switch(env, pw):
    """Survey module plays 3 recordings, enforces playback, switches language in place, and stores per-clip answers."""
    setup_clips(env, ["example_survey"], n=3)
    set_setting(env, "device.block_mobile", "false")
    set_setting(env, "stimuli.clips_per_participant", "0")
    set_setting(env, "modules.enabled", '["example_survey"]')

    ctx, page = new_page(pw)
    try:
        fill_intro_and_volume(page, f"{env['url']}/?c=OPENCODE&lang=en")

        # Clip 1: locked until played completely
        page.wait_for_selector("#survey-form.locked")
        assert page.locator("#submit").is_disabled()
        assert "Short Context Questionnaire" in page.locator("h1").inner_text()

        page.click("#play")
        page.wait_for_selector("#survey-form:not(.locked)", timeout=15000)
        assert not page.locator("#submit").is_disabled()

        # Submitting empty blocks with error message
        page.click("#submit")
        assert not page.locator("#msg").is_hidden()

        page.check("input[name=sq_visit_purpose][value=rest]")
        page.check("input[name=sq_noticed_sounds][value=birds]")
        page.check("input[name=sq_noticed_sounds][value=water]")
        page.check("input[name=sq_comfort][value='4']")

        # Switch language to German in place and verify answers remain checked
        page.click("#lang-switch button[data-lang=de]")
        assert "Kurzer Kontext-Fragebogen" in page.locator("h1").inner_text()
        assert page.locator("input[name=sq_visit_purpose][value=rest]").is_checked()
        assert page.locator("input[name=sq_noticed_sounds][value=birds]").is_checked()

        page.fill("#sq-notes", "Sehr angenehm")
        page.click("#submit")

        # Clip 2 (optional notes left blank)
        page.wait_for_selector("#survey-form.locked", timeout=10000)
        assert page.locator("#submit").is_disabled()
        page.click("#play")
        page.wait_for_selector("#survey-form:not(.locked)", timeout=15000)
        assert not page.locator("#submit").is_disabled()
        page.check("input[name=sq_visit_purpose][value=walk]")
        page.check("input[name=sq_noticed_sounds][value=traffic]")
        page.check("input[name=sq_comfort][value='2']")
        page.click("#submit")

        # Clip 3 (optional notes left blank)
        page.wait_for_selector("#survey-form.locked", timeout=10000)
        assert page.locator("#submit").is_disabled()
        page.click("#play")
        page.wait_for_selector("#survey-form:not(.locked)", timeout=15000)
        assert not page.locator("#submit").is_disabled()
        page.check("input[name=sq_visit_purpose][value=commute]")
        page.check("input[name=sq_noticed_sounds][value=voices]")
        page.check("input[name=sq_comfort][value='5']")
        page.click("#submit")

        page.wait_for_function("document.querySelector('h1') && /thank|dank/i.test(document.querySelector('h1').textContent)", timeout=10000)

        rows = db(env, "SELECT clip_id, question_id, answer_text FROM survey_answers ORDER BY answer_id")
        by_clip = {}
        for cid, q, a in rows:
            by_clip.setdefault(cid, {})[q] = a
        assert set(by_clip.keys()) == {1, 2, 3}
        assert {v["visit_purpose"] for v in by_clip.values()} == {"rest", "walk", "commute"}

        # Admin Groups & Report UI show 1 started / 1 finished for OPENCODE and survey CSV export link
        page.goto(f"{env['url']}/admin.php")
        page.fill("input[name=password]", "secret-pw")
        page.press("input[name=password]", "Enter")
        page.wait_for_selector("a[href='admin.php?tab=groups']")
        page.click("a[href='admin.php?tab=groups']")
        open_row = page.locator("tr", has_text="OPEN-CODE")
        assert open_row.locator("td").nth(5).inner_text().strip() == "1"

        page.goto(f"{env['url']}/report.php")
        page.wait_for_selector("#t-codes tr")
        rep_row = page.locator("#t-codes tr", has_text="OPEN-CODE")
        assert rep_row.locator("td").nth(2).inner_text().strip() == "1"
        assert rep_row.locator("td").nth(3).inner_text().strip() == "1"

        # Groups filter includes OPENCODE's group (even though no PAQ session ran) and 4 Data exposes survey CSV links
        assert page.locator("#opts input[name='g[]'][value='open']").is_checked()
        assert page.locator("#data-links a[href='report.php?download=survey&module=example_survey']").count() == 1
        assert page.locator("#data-links a[href='report.php?download=survey_long']").count() == 1

        # Checking "include test groups" propagates include_test=1 to CSV download links
        page.check("#opts input[name=include_test]")
        page.wait_for_load_state("networkidle")
        page.wait_for_selector("#data-links a[href*='include_test=1']")
        assert page.locator("#data-links a[href*='download=survey&module=example_survey'][href*='include_test=1']").count() == 1
        assert page.locator("#data-links a[href*='download=survey_long'][href*='include_test=1']").count() == 1
        assert page.problems == []
    finally:
        ctx.close()


def test_paq_then_survey_and_resume_in_browser(env, pw):
    """Multi-module flow (PAQ -> example_survey) and resume on reload before submitting survey."""
    setup_clips(env, ["paq", "example_survey"], n=1)
    set_setting(env, "device.block_mobile", "false")
    set_setting(env, "attention.enabled", "false")
    set_setting(env, "stimuli.clips_per_participant", "1")
    set_setting(env, "modules.enabled", '["paq", "example_survey"]')

    ctx, page = new_page(pw)
    try:
        fill_intro_and_volume(page, f"{env['url']}/?c=TSTGCODE&lang=en")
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


def test_survey_then_paq_preserves_metadata_and_links_person(env, pw):
    """Reverse direction (example_survey -> paq): preserves demographics/ISO metadata and links person_id."""
    setup_clips(env, ["example_survey", "paq"], n=1)
    set_setting(env, "device.block_mobile", "false")
    set_setting(env, "attention.enabled", "false")
    set_setting(env, "stimuli.clips_per_participant", "1")
    set_setting(env, "modules.enabled", '["example_survey", "paq"]')

    ctx, page = new_page(pw)
    try:
        fill_intro_and_volume(page, f"{env['url']}/?c=TSTGCODE&lang=en")

        # Part 1: Survey
        page.wait_for_selector("input[name=sq_visit_purpose]")
        page.check("input[name=sq_visit_purpose][value=walk]")
        page.check("input[name=sq_noticed_sounds][value=birds]")
        page.check("input[name=sq_comfort][value='5']")
        page.click("#submit")

        # Part 2: PAQ -> Continue -> Instructions -> PAQ
        page.wait_for_selector(".panel.part", timeout=10000)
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
        assert srow[1:] == ("25-34", "resident", "lay", "recorded", "laboratory")
        assert prow[0] == srow[0] and prow[1:] == ("25-34", "resident", "lay")
        assert page.problems == []
    finally:
        ctx.close()


def test_report_questionnaire_overview_browser_filters(env, pw):
    """Report Questionnaires overview filters consistently by include_test and Groups, and safely escapes free text."""
    setup_clips(env, ["example_survey"], n=1)
    set_setting(env, "device.block_mobile", "false")
    set_setting(env, "stimuli.clips_per_participant", "1")
    set_setting(env, "stimuli.require_full_play", "false")
    set_setting(env, "modules.enabled", '["example_survey"]')

    # 1) Normal group completed session
    ctx1, p1 = new_page(pw)
    try:
        fill_intro_and_volume(p1, f"{env['url']}/?c=OPENCODE&lang=en")
        p1.wait_for_selector("input[name=sq_visit_purpose]")
        p1.check("input[name=sq_visit_purpose][value=rest]")
        p1.check("input[name=sq_noticed_sounds][value=birds]")
        p1.check("input[name=sq_comfort][value='4']")
        p1.fill("#sq-notes", "Quiet normal park")
        p1.click("#submit")
        p1.wait_for_function("document.querySelector('h1') && /thank|dank/i.test(document.querySelector('h1').textContent)", timeout=10000)
    finally:
        ctx1.close()

    # 2) Test group completed session with HTML payload in free text
    ctx2, p2 = new_page(pw)
    try:
        fill_intro_and_volume(p2, f"{env['url']}/?c=TSTGCODE&lang=en")
        p2.wait_for_selector("input[name=sq_visit_purpose]")
        p2.check("input[name=sq_visit_purpose][value=walk]")
        p2.check("input[name=sq_noticed_sounds][value=traffic]")
        p2.check("input[name=sq_comfort][value='2']")
        p2.fill("#sq-notes", "<img src=x onerror=alert(1)> Test garden")
        p2.click("#submit")
        p2.wait_for_function("document.querySelector('h1') && /thank|dank/i.test(document.querySelector('h1').textContent)", timeout=10000)
    finally:
        ctx2.close()

    # 3) Inspect report.php UI in browser
    ctx3, page = new_page(pw)
    try:
        page.goto(f"{env['url']}/admin.php")
        page.fill("input[name=password]", "secret-pw")
        page.press("input[name=password]", "Enter")
        page.wait_for_selector("a[href='admin.php?tab=groups']")

        page.goto(f"{env['url']}/report.php")
        page.wait_for_selector("#survey-results")
        txt_off = page.locator("#survey-results").inner_text()
        assert "Quiet normal park" in txt_off
        assert "Test garden" not in txt_off

        # Include test groups -> both normal and test appear, and HTML payload is escaped (no img[src=x] element)
        with page.expect_navigation():
            page.check("#opts input[name=include_test]")
        page.wait_for_selector("#opts input[name='g[]'][value='test']")
        txt_on = page.locator("#survey-results").inner_text()
        assert "Quiet normal park" in txt_on and "Test garden" in txt_on
        assert page.locator("#survey-results img[src='x']").count() == 0

        # Select only test group -> only Test garden remains visible
        with page.expect_navigation():
            page.uncheck("#opts input[name='g[]'][value='open']")
        page.wait_for_selector("#survey-results")
        txt_test_only = page.locator("#survey-results").inner_text()
        assert "Test garden" in txt_test_only
        assert "Quiet normal park" not in txt_test_only
        assert page.problems == []
    finally:
        ctx3.close()


def test_admin_report_tab_paq_and_survey_test_groups_flow(env, pw):
    """Admin Report tab iframe + top CSV link handle PAQ test group + survey test group, include_test toggle, and selecting only the survey group."""
    setup_clips(env, ["paq", "example_survey"], n=1)
    set_setting(env, "device.block_mobile", "false")
    set_setting(env, "attention.enabled", "false")
    set_setting(env, "stimuli.clips_per_participant", "1")
    set_setting(env, "stimuli.require_full_play", "false")
    set_setting(env, "modules.enabled", '["paq", "example_survey"]')

    # Log into admin and create two test groups: pilot_test (PAQ) and survey_test (example_survey)
    ctx, page = new_page(pw)
    try:
        page.goto(f"{env['url']}/admin.php")
        page.fill("input[name=password]", "secret-pw")
        page.press("input[name=password]", "Enter")
        page.wait_for_selector("a[href='admin.php?tab=groups']")
        page.goto(f"{env['url']}/admin.php?tab=groups")
        page.wait_for_selector("input[name=name]")
        for gname in ("pilot_test", "survey_test"):
            page.fill("form.card input[name=name]", gname)
            page.fill("form.card input[name=until]", "")
            page.check("form.card input[name=test]")
            with page.expect_navigation():
                page.click("form.card button")
        page.wait_for_selector("a[href*='admin.php?tab=groups&code=']")
        import csv as _csv
        rows = list(_csv.DictReader((env["priv"] / "access_codes.csv").open(encoding="utf-8")))
        code_paq = next(r["code"] for r in rows if r["note"] == "pilot_test").replace("-", "")
        code_srv = next(r["code"] for r in rows if r["note"] == "survey_test").replace("-", "")
    finally:
        ctx.close()

    # Complete PAQ in pilot_test
    c_paq, p_paq = new_page(pw)
    try:
        fill_intro_and_volume(p_paq, f"{env['url']}/?c={code_paq}&lang=en")
        p_paq.wait_for_selector("ol.muted")
        p_paq.click("#go")
        p_paq.wait_for_selector("#paq")
        for k in ["pleasant", "vibrant", "eventful", "chaotic", "annoying", "monotonous", "uneventful", "calm"]:
            p_paq.check(f"input[name={k}][value='4']")
        p_paq.click("#submit")
        p_paq.wait_for_selector(".panel.part", timeout=10000)
    finally:
        c_paq.close()

    # Complete example_survey in survey_test
    c_srv, p_srv = new_page(pw)
    try:
        fill_intro_and_volume(p_srv, f"{env['url']}/?c={code_srv}&lang=en")
        p_srv.wait_for_selector("ol.muted")
        p_srv.click("#go")
        p_srv.wait_for_selector("#paq")
        for k in ["pleasant", "vibrant", "eventful", "chaotic", "annoying", "monotonous", "uneventful", "calm"]:
            p_srv.check(f"input[name={k}][value='3']")
        p_srv.click("#submit")
        p_srv.wait_for_selector(".panel.part", timeout=10000)
        p_srv.click("#go")
        p_srv.wait_for_selector("input[name=sq_visit_purpose]")
        p_srv.check("input[name=sq_visit_purpose][value=rest]")
        p_srv.check("input[name=sq_noticed_sounds][value=birds]")
        p_srv.check("input[name=sq_comfort][value='5']")
        p_srv.fill("#sq-notes", "Survey test group note")
        p_srv.click("#submit")
        p_srv.wait_for_function("document.querySelector('h1') && /thank|dank/i.test(document.querySelector('h1').textContent)", timeout=10000)
    finally:
        c_srv.close()

    # Open admin.php?tab=report (with iframe#rep-frame)
    ctx2, page = new_page(pw)
    try:
        page.goto(f"{env['url']}/admin.php")
        page.fill("input[name=password]", "secret-pw")
        page.press("input[name=password]", "Enter")
        page.wait_for_selector("a[href='admin.php?tab=report']")
        page.goto(f"{env['url']}/admin.php?tab=report")
        page.wait_for_selector("iframe#rep-frame")
        frame = page.frame_locator("iframe#rep-frame")
        frame.locator("#survey-kpis").wait_for()

        # Filter OFF: neither pilot_test nor survey_test in Groups list or Questionnaire overview, and top CSV excludes survey_test
        assert frame.locator("#opts input[name='g[]'][value='survey_test']").count() == 0
        assert "Survey test group note" not in frame.locator("#survey-results").inner_text()
        top_href_off = page.locator("a.survey-csv").first.get_attribute("href")
        csv_off = page.request.get(f"{env['url']}/{top_href_off}").text()
        assert "Survey test group note" not in csv_off

        # Toggle include_test ON inside iframe -> both pilot_test and survey_test appear, top CSV link updates
        frame.locator("#opts input[name=include_test]").check()
        frame.locator("#opts input[name='g[]'][value='survey_test']").wait_for()
        assert frame.locator("#opts input[name='g[]'][value='pilot_test']").is_checked()
        assert frame.locator("#opts input[name='g[]'][value='survey_test']").is_checked()
        assert "Survey test group note" in frame.locator("#survey-results").inner_text()
        assert "Example Survey included" in frame.locator("#survey-kpis").inner_text()

        top_href_on = page.locator("a.survey-csv").first.get_attribute("href")
        assert "include_test=1" in top_href_on
        csv_on = page.request.get(f"{env['url']}/{top_href_on}").text()
        assert "Survey test group note" in csv_on

        # Select ONLY survey_test inside iframe -> survey overview & top CSV still return survey_test
        for box in frame.locator("#opts input[name='g[]']").all():
            val = box.get_attribute("value")
            if val != "survey_test" and box.is_checked():
                box.uncheck()
                break
        # Uncheck any remaining non-survey_test groups cleanly
        while True:
            others = [b for b in frame.locator("#opts input[name='g[]']:checked").all() if b.get_attribute("value") != "survey_test"]
            if not others:
                break
            others[0].uncheck()
        frame.locator("#survey-results").wait_for()
        assert "Survey test group note" in frame.locator("#survey-results").inner_text()
        top_href_sel = page.locator("a.survey-csv").first.get_attribute("href")
        assert "gsel=1" in top_href_sel and "survey_test" in top_href_sel
        csv_sel = page.request.get(f"{env['url']}/{top_href_sel}").text()
        assert "Survey test group note" in csv_sel
        assert page.problems == []
    finally:
        ctx2.close()
