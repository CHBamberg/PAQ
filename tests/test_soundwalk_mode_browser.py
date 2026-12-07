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
