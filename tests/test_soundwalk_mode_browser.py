"""Browser tests for Soundwalk mode (no volume, no audio, label display, GPS consent) and standalone questionnaires."""
from __future__ import annotations

import json
import sqlite3

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

KEYS = ["pleasant", "vibrant", "eventful", "chaotic", "annoying", "monotonous", "uneventful", "calm"]
CODE = "SWMD-CODE"


def db(env, sql, *a):
    with sqlite3.connect(env["db"]) as c:
        rows = c.execute(sql, a).fetchall()
        c.commit()
        return rows


def set_setting(env, key, val):
    db(env, "INSERT OR REPLACE INTO settings (skey, svalue, updated_at) VALUES (?, ?, '2026-01-01T00:00:00Z')", key, json.dumps(val))


@pytest.fixture(scope="module")
def sw_site(env):
    db(env, "DELETE FROM clip_use")
    for i in range(1, 3):
        db(env, "UPDATE clips SET label = ? WHERE clip_id = ?", f"Soundwalk Stop {i}", i)
        db(env, "INSERT INTO clip_use (clip_id, module_id) VALUES (?, 'paq')", i)
    with open(env["priv"] / "access_codes.csv", "a", encoding="utf-8") as f:
        f.write("SWMDCODE,0,,test\n")
    yield env
    set_setting(env, "modules.enabled", ["paq"])
    db(env, "DELETE FROM settings WHERE skey IN ('soundwalk.mode', 'soundwalk.gps_enabled', 'stimuli.randomise_order', 'interface.demographics', 'interface.listening_situation')")


def test_soundwalk_paq_browser_skips_volume_and_hides_player(sw_site):
    set_setting(sw_site, "modules.enabled", ["paq"])
    set_setting(sw_site, "soundwalk.mode", "soundwalk")
    set_setting(sw_site, "soundwalk.gps_enabled", True)
    set_setting(sw_site, "stimuli.randomise_order", False)
    set_setting(sw_site, "interface.demographics", False)
    set_setting(sw_site, "interface.listening_situation", False)

    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(
            geolocation={"latitude": 49.895, "longitude": 10.901, "accuracy": 10},
            permissions=["geolocation"],
        )
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        page.goto(f"{sw_site['url']}/?c={CODE}&lang=en")
        page.wait_for_selector("#consent")
        assert page.locator("#gps-consent").is_visible()
        page.check("#consent")
        page.click("#go")

        # Volume page skipped -> instructions page
        page.wait_for_selector("#go")
        assert page.locator("#play").count() == 0
        page.click("#go")

        # Stop 1: no audio player, shows label
        page.wait_for_selector(".location-card")
        assert page.locator(".player").count() == 0
        assert "Soundwalk Stop 1" in page.locator(".location-card").inner_text()
        for k in KEYS:
            page.check(f"input[name='{k}'][value='4']")
        page.click("#submit")

        # Stop 2
        page.wait_for_function("() => document.querySelector('.location-card')?.innerText.includes('Soundwalk Stop 2')")
        assert "Soundwalk Stop 2" in page.locator(".location-card").inner_text()
        for k in KEYS:
            page.check(f"input[name='{k}'][value='3']")
        page.click("#submit")

        page.wait_for_function("() => document.querySelector('main')?.innerText.includes('Thank you!')")
        assert "Thank you!" in page.locator("main").inner_text()
        assert errors == []
        browser.close()

    rows = db(sw_site, "SELECT environment_source, study_type, finished_at FROM participants ORDER BY started_at DESC LIMIT 1")
    assert rows and rows[0][0] == "real" and rows[0][1] == "field" and rows[0][2] is not None


def test_standalone_survey_browser_in_soundwalk_mode(sw_site):
    set_setting(sw_site, "modules.enabled", ["example_survey"])
    set_setting(sw_site, "soundwalk.mode", "soundwalk")
    set_setting(sw_site, "soundwalk.gps_enabled", False)
    set_setting(sw_site, "interface.demographics", False)
    set_setting(sw_site, "interface.listening_situation", False)

    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        page.goto(f"{sw_site['url']}/?c={CODE}&lang=en")
        page.wait_for_selector("#consent")
        assert page.locator("#gps-consent").count() == 0
        page.check("#consent")
        page.click("#go")

        # Standalone survey renders directly with no audio player
        page.wait_for_selector("#survey-form")
        assert page.locator(".player").count() == 0
        page.check("input[name='sq_visit_purpose'][value='walk']")
        page.check("input[name='sq_noticed_sounds'][value='birds']")
        page.check("input[name='sq_comfort'][value='5']")
        page.fill("#sq-notes", "Peaceful garden")
        page.click("#submit")

        page.wait_for_function("() => document.querySelector('main')?.innerText.includes('Thank you!')")
        assert "Thank you!" in page.locator("main").inner_text()
        assert errors == []
        browser.close()


def test_group_soundwalk_setting_hides_player_for_paq_and_rgt_while_clip_group_keeps_player(sw_site):
    """Per-group soundwalk.mode=soundwalk in group_settings hides players in PAQ & RGT; clip-mode group keeps player."""
    # Ensure study-wide mode is clip, and only SWMDCODE has group_settings soundwalk.mode = "soundwalk"
    db(sw_site, "DELETE FROM settings WHERE skey = 'soundwalk.mode'")
    db(sw_site, "DELETE FROM group_settings WHERE gcode = 'SWMDCODE'")
    db(sw_site, "INSERT INTO group_settings (gcode, skey, svalue, updated_at) VALUES ('SWMDCODE', 'soundwalk.mode', '\"soundwalk\"', '2026-01-01T00:00:00Z')")
    db(sw_site, "DELETE FROM clip_use WHERE module_id = 'rgt'")
    for i in range(1, 5):
        db(sw_site, "UPDATE clips SET label = ? WHERE clip_id = ?", f"Soundwalk Stop {i}", i)
        db(sw_site, "INSERT OR IGNORE INTO clip_use (clip_id, module_id) VALUES (?, 'rgt')", i)
    set_setting(sw_site, "interface.demographics", False)
    set_setting(sw_site, "interface.listening_situation", False)

    try:
        # 1. PAQ in soundwalk group: no volume page, no .player
        set_setting(sw_site, "modules.enabled", ["paq"])
        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.goto(f"{sw_site['url']}/?c={CODE}&lang=en")
            page.wait_for_selector("#consent")
            page.check("#consent")
            page.click("#go")
            page.wait_for_selector("#go")
            assert page.locator("#play").count() == 0
            page.click("#go")
            page.wait_for_selector(".location-card")
            assert page.locator(".player").count() == 0
            assert page.locator("#play").count() == 0
            browser.close()

        # 2. RGT in soundwalk group: no volume page, no .playbtn, select buttons enabled immediately
        set_setting(sw_site, "modules.enabled", ["rgt"])
        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.goto(f"{sw_site['url']}/?c={CODE}&lang=en")
            page.wait_for_selector("#consent")
            page.check("#consent")
            page.click("#go")
            page.wait_for_selector("#go")
            assert page.locator("#play").count() == 0
            page.click("#go")
            page.wait_for_selector(".clips .location-label")
            assert page.locator(".playbtn").count() == 0
            assert not page.locator(".selbtn").first.is_disabled()
            browser.close()

        # 3. Clip-mode group (OPENCODE) in the same study still shows volume page (#play)
        set_setting(sw_site, "modules.enabled", ["paq"])
        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.goto(f"{sw_site['url']}/?c=OPENCODE&lang=en")
            page.wait_for_selector("#consent")
            page.check("#consent")
            page.click("#go")
            page.wait_for_selector("#play")
            assert page.locator("#play").is_visible()
            browser.close()
    finally:
        db(sw_site, "DELETE FROM group_settings WHERE gcode = 'SWMDCODE'")
        db(sw_site, "DELETE FROM clip_use WHERE module_id = 'rgt'")
        set_setting(sw_site, "modules.enabled", ["paq"])


def test_group_soundwalk_survey_with_assigned_recordings_hides_player(sw_site):
    """Exact user repro: only example_survey enabled, recordings assigned, group soundwalk.mode=soundwalk -> no player."""
    db(sw_site, "DELETE FROM settings WHERE skey = 'soundwalk.mode'")
    db(sw_site, "DELETE FROM group_settings WHERE gcode = 'SWMDCODE'")
    db(sw_site, "INSERT INTO group_settings (gcode, skey, svalue, updated_at) VALUES ('SWMDCODE', 'soundwalk.mode', '\"soundwalk\"', '2026-01-01T00:00:00Z')")
    db(sw_site, "DELETE FROM clip_use WHERE module_id = 'example_survey'")
    db(sw_site, "UPDATE clips SET label = 'Market Stop' WHERE clip_id = 1")
    db(sw_site, "INSERT INTO clip_use (clip_id, module_id) VALUES (1, 'example_survey')")
    set_setting(sw_site, "modules.enabled", ["example_survey"])
    set_setting(sw_site, "interface.demographics", False)
    set_setting(sw_site, "interface.listening_situation", False)

    try:
        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))

            page.goto(f"{sw_site['url']}/?c={CODE}&lang=en")
            page.wait_for_selector("#consent")
            page.check("#consent")
            page.click("#go")

            page.wait_for_selector("#survey-form")
            assert page.locator(".player").count() == 0
            assert page.locator("#play").count() == 0
            assert "Market Stop" in page.locator(".location-card").inner_text()

            page.check("input[name='sq_visit_purpose'][value='walk']")
            page.check("input[name='sq_noticed_sounds'][value='birds']")
            page.check("input[name='sq_comfort'][value='4']")
            page.click("#submit")

            page.wait_for_function("() => document.querySelector('main')?.innerText.includes('Thank you!')")
            assert errors == []
            browser.close()

        row = db(sw_site, "SELECT environment_source, study_type, finished_at FROM survey_sessions ORDER BY started_at DESC LIMIT 1")[0]
        assert row[0] == "real" and row[1] == "field" and row[2] is not None
    finally:
        db(sw_site, "DELETE FROM group_settings WHERE gcode = 'SWMDCODE'")
        db(sw_site, "DELETE FROM clip_use WHERE module_id = 'example_survey'")
        set_setting(sw_site, "modules.enabled", ["paq"])


def test_soundwalk_gps_permission_denied_proceeds_without_gps(sw_site):
    """When browser geolocation permission is denied, soundwalk session completes and stores NULL GPS columns."""
    set_setting(sw_site, "modules.enabled", ["paq"])
    set_setting(sw_site, "soundwalk.mode", "soundwalk")
    set_setting(sw_site, "soundwalk.gps_enabled", True)
    set_setting(sw_site, "stimuli.randomise_order", False)
    set_setting(sw_site, "interface.demographics", False)
    set_setting(sw_site, "interface.listening_situation", False)

    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context()
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script("""
            Object.defineProperty(navigator, 'geolocation', {
                value: {
                    getCurrentPosition: function(_ok, err) {
                        if (err) err({ code: 1, message: 'User denied Geolocation' });
                    }
                }
            });
        """)

        page.goto(f"{sw_site['url']}/?c={CODE}&lang=en")
        page.wait_for_selector("#consent")
        assert page.locator("#gps-consent").is_visible()
        page.check("#consent")
        page.click("#go")

        page.wait_for_selector("#go")
        assert page.locator("#play").count() == 0
        page.click("#go")

        page.wait_for_selector(".location-card")
        assert page.locator(".player").count() == 0
        for k in KEYS:
            page.check(f"input[name='{k}'][value='4']")
        page.click("#submit")

        page.wait_for_function("() => document.querySelector('.location-card')?.innerText.includes('Soundwalk Stop 2')")
        for k in KEYS:
            page.check(f"input[name='{k}'][value='3']")
        page.click("#submit")

        page.wait_for_function("() => document.querySelector('main')?.innerText.includes('Thank you!')")
        assert errors == []
        browser.close()

    pid, src, stype, fin = db(sw_site, "SELECT participant_id, environment_source, study_type, finished_at FROM participants ORDER BY started_at DESC LIMIT 1")[0]
    assert src == "real" and stype == "field" and fin is not None
    gps_rows = db(
        sw_site,
        "SELECT r.latitude, r.longitude, r.accuracy_m, r.gps_timestamp FROM ratings r JOIN presentations p ON p.presentation_id = r.presentation_id WHERE p.participant_id = ?",
        pid,
    )
    assert len(gps_rows) == 2
    assert all(row == (None, None, None, None) for row in gps_rows)


@pytest.mark.parametrize("profile,lang,end_text", [
    ("Pixel 5", "de", "Vielen Dank!"),
    ("iPhone 13", "it", "Grazie!"),
])
def test_soundwalk_mobile_profiles_de_and_it(sw_site, profile, lang, end_text):
    """Soundwalk mode works on mobile profiles (Pixel 5 / iPhone 13) in German and Italian without overflow."""
    set_setting(sw_site, "modules.enabled", ["paq"])
    set_setting(sw_site, "soundwalk.mode", "soundwalk")
    set_setting(sw_site, "soundwalk.gps_enabled", True)
    set_setting(sw_site, "device.block_mobile", False)
    set_setting(sw_site, "stimuli.randomise_order", False)
    set_setting(sw_site, "interface.demographics", False)
    set_setting(sw_site, "interface.listening_situation", False)

    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        opts = dict(p.devices[profile])
        opts["geolocation"] = {"latitude": 49.895, "longitude": 10.901, "accuracy": 12}
        opts["permissions"] = ["geolocation"]
        ctx = browser.new_context(**opts)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        page.goto(f"{sw_site['url']}/?c={CODE}&lang={lang}")
        page.wait_for_selector("#consent")
        assert page.locator("#gps-consent").is_visible()
        w = page.evaluate("[document.documentElement.scrollWidth, document.body.scrollWidth]")
        assert max(w) <= page.viewport_size["width"] + 1
        page.check("#consent")
        page.click("#go")

        page.wait_for_selector("#go")
        assert page.locator("#play").count() == 0
        page.click("#go")

        page.wait_for_selector(".location-card")
        assert page.locator(".player").count() == 0
        w2 = page.evaluate("[document.documentElement.scrollWidth, document.body.scrollWidth]")
        assert max(w2) <= page.viewport_size["width"] + 1
        for k in KEYS:
            page.check(f"input[name='{k}'][value='4']")
        page.click("#submit")

        page.wait_for_function("() => document.querySelector('.location-card')?.innerText.includes('Soundwalk Stop 2')")
        for k in KEYS:
            page.check(f"input[name='{k}'][value='5']")
        page.click("#submit")

        page.wait_for_function("(t) => document.querySelector('main')?.innerText.includes(t)", arg=end_text)
        assert errors == []
        browser.close()

    row = db(sw_site, "SELECT language, environment_source, study_type, finished_at FROM participants ORDER BY started_at DESC LIMIT 1")[0]
    assert row[0] == lang and row[1] == "real" and row[2] == "field" and row[3] is not None


def test_soundwalk_clip_steps_combination_prss_ros_comment(sw_site):
    """Clip-step modules (interview, PRSS, ROS, comment) work together in soundwalk mode with zero audio/play_events."""
    set_setting(sw_site, "modules.enabled", ["interview", "paq", "prss", "ros", "comment"])
    set_setting(sw_site, "soundwalk.mode", "soundwalk")
    set_setting(sw_site, "soundwalk.gps_enabled", False)
    set_setting(sw_site, "stimuli.clips_per_participant", 1)
    set_setting(sw_site, "interface.demographics", False)
    set_setting(sw_site, "interface.listening_situation", False)

    try:
        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))

            page.goto(f"{sw_site['url']}/?c={CODE}&lang=en")
            page.wait_for_selector("#consent")
            page.check("#consent")
            page.click("#go")

            page.wait_for_selector("#go")
            assert page.locator("#play").count() == 0
            page.click("#go")

            # Step 1: interview
            page.wait_for_selector("#interview-done")
            assert page.locator(".player").count() == 0
            page.click("#interview-done")

            # Step 2: PAQ
            page.wait_for_selector("#paq")
            for k in KEYS:
                page.check(f"input[name='{k}'][value='4']")
            page.click("#submit")

            # Step 3: PRSS (5 items)
            page.wait_for_selector("#go-prss")
            for i in range(1, 6):
                page.check(f"input[name='prss_prss{i}'][value='5']")
            page.click("#go-prss")

            # Step 4: ROS (6 items)
            page.wait_for_selector("#go-ros")
            for i in range(1, 7):
                page.check(f"input[name='ros_ros{i}'][value='4']")
            page.click("#go-ros")

            # Step 5: Comment
            page.wait_for_selector("#comment-input")
            page.fill("#comment-input", "Birds and breeze at the park")
            page.click("#comment-next")

            page.wait_for_function("() => document.querySelector('main')?.innerText.includes('Thank you!')")
            assert errors == []
            browser.close()

        pid = db(sw_site, "SELECT participant_id FROM participants ORDER BY started_at DESC LIMIT 1")[0][0]
        pres_id = db(sw_site, "SELECT presentation_id FROM presentations WHERE participant_id = ?", pid)[0][0]
        assert db(sw_site, "SELECT COUNT(*) FROM play_events WHERE presentation_id = ?", pres_id)[0][0] == 0
        assert db(sw_site, "SELECT COUNT(*) FROM interview_steps WHERE presentation_id = ?", pres_id)[0][0] >= 2
        assert db(sw_site, "SELECT COUNT(*) FROM scale_answers WHERE presentation_id = ?", pres_id)[0][0] == 11
        assert db(sw_site, "SELECT comment_text FROM comments WHERE participant_id = ?", pid)[0][0] == "Birds and breeze at the park"
    finally:
        db(sw_site, "DELETE FROM settings WHERE skey = 'stimuli.clips_per_participant'")
        set_setting(sw_site, "modules.enabled", ["paq"])


def test_soundwalk_group_mode_transition_and_multi_module_sequence(sw_site):
    """Group transition from clip -> soundwalk takes effect on new sessions; multi-module paq -> example_survey shares person_id."""
    db(sw_site, "DELETE FROM settings WHERE skey = 'soundwalk.mode'")
    db(sw_site, "DELETE FROM group_settings WHERE gcode = 'SWMDCODE'")
    db(sw_site, "DELETE FROM clip_use WHERE module_id = 'example_survey'")
    set_setting(sw_site, "modules.enabled", ["paq", "example_survey"])
    set_setting(sw_site, "stimuli.clips_per_participant", 1)
    set_setting(sw_site, "interface.demographics", False)
    set_setting(sw_site, "interface.listening_situation", False)

    try:
        # 1. Initially clip mode -> volume page (#play) is shown
        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.goto(f"{sw_site['url']}/?c={CODE}&lang=en")
            page.wait_for_selector("#consent")
            page.check("#consent")
            page.click("#go")
            page.wait_for_selector("#play")
            assert page.locator("#play").is_visible()
            browser.close()

        # 2. Switch group to soundwalk -> new session skips volume, completes paq -> example_survey without audio
        db(sw_site, "INSERT INTO group_settings (gcode, skey, svalue, updated_at) VALUES ('SWMDCODE', 'soundwalk.mode', '\"soundwalk\"', '2026-01-01T00:00:00Z')")
        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))

            page.goto(f"{sw_site['url']}/?c={CODE}&lang=en")
            page.wait_for_selector("#consent")
            page.check("#consent")
            page.click("#go")

            # Instructions (no volume page)
            page.wait_for_selector("#go")
            assert page.locator("#play").count() == 0
            page.click("#go")

            # PAQ stop (no player)
            page.wait_for_selector(".location-card")
            assert page.locator(".player").count() == 0
            for k in KEYS:
                page.check(f"input[name='{k}'][value='4']")
            page.click("#submit")

            # Part transition screen -> standalone example_survey
            page.wait_for_selector("#go")
            page.click("#go")

            page.wait_for_selector("#survey-form")
            assert page.locator(".player").count() == 0
            page.check("input[name='sq_visit_purpose'][value='walk']")
            page.check("input[name='sq_noticed_sounds'][value='birds']")
            page.check("input[name='sq_comfort'][value='5']")
            page.click("#submit")

            page.wait_for_function("() => document.querySelector('main')?.innerText.includes('Thank you!')")
            assert errors == []
            browser.close()

        p_row = db(sw_site, "SELECT participant_id, person_id, environment_source, study_type FROM participants ORDER BY started_at DESC LIMIT 1")[0]
        s_row = db(sw_site, "SELECT person_id, environment_source, study_type, finished_at FROM survey_sessions ORDER BY started_at DESC LIMIT 1")[0]
        assert p_row[1] == s_row[0]
        assert p_row[2:] == ("real", "field")
        assert s_row[1:3] == ("real", "field") and s_row[3] is not None
    finally:
        db(sw_site, "DELETE FROM group_settings WHERE gcode = 'SWMDCODE'")
        db(sw_site, "DELETE FROM settings WHERE skey = 'stimuli.clips_per_participant'")
        set_setting(sw_site, "modules.enabled", ["paq"])
