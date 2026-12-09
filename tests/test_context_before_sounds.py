"""Tests for Short Context Questionnaire (example_survey) running once before any sound."""
from __future__ import annotations

import csv
import io
import json
import sqlite3
import urllib.parse
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

from test_questionnaires import admin, assign_clips, call, csrf_token, set_setting


def test_example_survey_always_first_and_standalone_even_with_clips(env):
    """example_survey runs once before PAQ/RGT regardless of configured order or clip_use rows."""
    assign_clips(env, "example_survey", [1, 2])
    for i in range(1, 5):
        with sqlite3.connect(env["db"]) as c:
            c.execute("INSERT OR IGNORE INTO clip_use (clip_id, module_id) VALUES (?, 'rgt')", (i,))

    set_setting(env, "stimuli.clips_per_participant", 3)
    set_setting(env, "modules.enabled", ["rgt", "paq", "example_survey"])

    s, cfg = call(env, "config")
    assert s == 200
    assert cfg["modules"] == ["example_survey", "rgt", "paq"]

    s, sess = call(env, "session", "POST", {
        "module": "example_survey", "language": "en", "access_code": "TSTGCODE",
    })
    assert s == 200, sess
    assert sess["volume_url"] is None
    assert [q["id"] for q in sess["questions"]] == ["visit_purpose", "noticed_sounds", "comfort", "notes"]

    pid = sess["participant_id"]
    s, nxt = call(env, f"next&pid={pid}")
    assert s == 200 and not nxt["done"]
    assert nxt["item"]["standalone"] is True
    assert nxt["item"]["n_total"] == 1

    s, resp = call(env, "response", "POST", {
        "participant_id": pid,
        "presentation_id": None,
        "answers": {"visit_purpose": "walk", "noticed_sounds": ["birds"], "comfort": 4, "notes": "pre-sound"},
    })
    assert s == 200 and resp["done"] is True

    op = admin(env)
    csv_txt = op.open(f"{env['url']}/report.php?download=survey&module=example_survey&include_test=1").read().decode("utf-8-sig")
    rows = [r for r in csv.DictReader(io.StringIO(csv_txt)) if r["participant_id"] == pid]
    assert len(rows) == 1 and rows[0]["visit_purpose"] == "walk" and rows[0]["notes"] == "pre-sound"


def test_other_survey_module_keeps_order_and_clips(env):
    """Other custom survey modules keep their configured order and per-clip presentations."""
    mod_dir = env["priv"] / "modules" / "custom_clip_survey"
    (mod_dir / "texts").mkdir(parents=True, exist_ok=True)
    (mod_dir / "module.json").write_text(json.dumps({
        "id": "custom_clip_survey",
        "name": "Custom Clip Survey",
        "short_name": "Custom",
        "kind": "survey",
        "status": "ready",
        "order": 40,
        "content": ["clips", "texts"],
        "questions": [{"id": "q1", "type": "single", "required": True, "options": ["a", "b"]}],
    }), encoding="utf-8")
    (mod_dir / "texts" / "en.json").write_text(json.dumps({
        "custom_clip_survey_title": "Custom",
        "custom_clip_survey_q_q1": "Pick one",
        "custom_clip_survey_q_q1_a": "A",
        "custom_clip_survey_q_q1_b": "B",
    }), encoding="utf-8")

    assign_clips(env, "custom_clip_survey", [1, 2])
    set_setting(env, "stimuli.clips_per_participant", 2)
    set_setting(env, "modules.enabled", ["paq", "custom_clip_survey"])

    s, cfg = call(env, "config")
    assert s == 200
    assert cfg["modules"] == ["paq", "custom_clip_survey"]

    s, sess = call(env, "session", "POST", {
        "module": "custom_clip_survey", "language": "en", "access_code": "TSTGCODE",
    })
    assert s == 200 and sess["volume_url"] is not None
    s, nxt = call(env, f"next&pid={sess['participant_id']}")
    assert nxt["item"].get("standalone") is not True
    assert nxt["item"]["n_total"] == 2


def test_in_progress_legacy_survey_session_with_presentations_continues(env):
    """Existing in-progress example_survey sessions that already have survey_presentations finish normally."""
    set_setting(env, "modules.enabled", ["example_survey"])
    set_setting(env, "stimuli.require_full_play", False)
    pid = "P-LEGACY-INPROG"
    with sqlite3.connect(env["db"]) as c:
        c.execute(
            "INSERT INTO survey_sessions (participant_id, module_id, person_id, access_code, language, started_at, config_version) "
            "VALUES (?, 'example_survey', ?, 'TSTGCODE', 'en', '2026-01-01T00:00:00Z', '1')",
            (pid, pid),
        )
        c.execute(
            "INSERT INTO survey_presentations (participant_id, module_id, order_index, clip_id) VALUES (?, 'example_survey', 1, 1)",
            (pid,),
        )
        pres_id = c.execute("SELECT presentation_id FROM survey_presentations WHERE participant_id = ?", (pid,)).fetchone()[0]

    s, nxt = call(env, f"next&pid={pid}")
    assert s == 200 and not nxt["done"]
    assert nxt["item"]["presentation_id"] == pres_id and nxt["item"]["n_total"] == 1

    s, resp = call(env, "response", "POST", {
        "participant_id": pid,
        "presentation_id": pres_id,
        "answers": {"visit_purpose": "rest", "noticed_sounds": ["water"], "comfort": 5},
    })
    assert s == 200 and resp["done"] is True


def test_browser_clip_and_soundwalk_order_calibration_and_resume(env):
    """Browser: example_survey runs once before PAQ (preserving PAQ volume calibration and reload/resume) and in soundwalk."""
    set_setting(env, "modules.enabled", ["paq", "example_survey"])
    set_setting(env, "soundwalk.mode", "clip")
    set_setting(env, "stimuli.clips_per_participant", 1)
    set_setting(env, "attention.enabled", False)
    set_setting(env, "interface.demographics", False)
    set_setting(env, "interface.listening_situation", False)

    # Note: conftest uses minimal 4-byte fLaC stubs; use real tiny WAV for volume calibration playback in browser
    import math, struct
    sr = 8000
    samples = b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / sr))) for i in range(int(sr * 0.3)))
    wav = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + len(samples), b"WAVE", b"fmt ", 16, 1, 1, sr, sr * 2, 2, 16, b"data", len(samples)) + samples
    with sqlite3.connect(env["db"]) as c:
        for fn in c.execute("SELECT filename FROM clips").fetchall():
            (env["base"] / "public" / "audio" / fn[0]).write_bytes(wav)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(f"{env['url']}/?c=TSTGCODE&lang=en")
        page.wait_for_selector("#consent")
        page.check("#consent")
        page.click("#go")

        # 1. example_survey appears FIRST with no audio player and no volume calibration
        page.wait_for_selector("#survey-form")
        assert page.locator(".player").count() == 0

        # Reload mid-example_survey -> Resume returns to #survey-form
        page.reload()
        page.wait_for_selector("#yes")
        page.click("#yes")
        page.wait_for_selector("#survey-form")

        page.click("input[name='sq_visit_purpose'][value='walk']")
        page.click("input[name='sq_noticed_sounds'][value='birds']")
        page.click("input[name='sq_comfort'][value='4']")
        page.click("#submit")

        # 2. Part transition -> PAQ volume calibration sound MUST still appear before PAQ clips
        page.wait_for_selector(".panel.part #go")
        page.click(".panel.part #go")
        page.wait_for_selector("#play")  # Volume calibration screen!
        page.click("#play")
        page.wait_for_selector("#go:not([disabled])")
        page.click("#go")

        # PAQ instructions -> rating
        page.wait_for_selector("#go")
        page.click("#go")
        page.wait_for_selector("#paq")
        for k in ["pleasant", "chaotic", "vibrant", "uneventful", "calm", "annoying", "eventful", "monotonous"]:
            page.check(f"input[name='{k}'][value='4']")
        page.click("#submit")
        page.wait_for_function("document.body.innerText.includes('Thank you')")
        browser.close()

    # Soundwalk mode: example_survey runs once before PAQ with no audio player/volume
    set_setting(env, "soundwalk.mode", "soundwalk")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(f"{env['url']}/?c=TSTGCODE&lang=en")
        page.wait_for_selector("#consent")
        page.check("#consent")
        page.click("#go")
        page.wait_for_selector("#survey-form")
        assert page.locator(".player").count() == 0
        page.click("input[name='sq_visit_purpose'][value='rest']")
        page.click("input[name='sq_noticed_sounds'][value='water']")
        page.click("input[name='sq_comfort'][value='5']")
        page.click("#submit")
        page.wait_for_selector(".panel.part #go")
        page.click(".panel.part #go")
        page.wait_for_selector("#go")
        page.click("#go")
        page.wait_for_selector(".location-card")
        browser.close()


def test_demographics_first_example_second_and_remaining_order(env):
    """Demographics first if selected, example_survey second if selected, remaining modules in configured relative order."""
    # 1. Configurable relative order of remaining modules with example_survey always first in runModules
    for i in range(1, 5):
        with sqlite3.connect(env["db"]) as c:
            c.execute("INSERT OR IGNORE INTO clip_use (clip_id, module_id) VALUES (?, 'rgt')", (i,))
    set_setting(env, "modules.enabled", ["rgt", "custom_clip_survey", "paq", "example_survey"])
    s, cfg = call(env, "config")
    assert s == 200 and cfg["modules"] == ["example_survey", "rgt", "custom_clip_survey", "paq"]

    set_setting(env, "modules.enabled", ["paq", "rgt", "custom_clip_survey", "example_survey"])
    s, cfg2 = call(env, "config")
    assert s == 200 and cfg2["modules"] == ["example_survey", "paq", "rgt", "custom_clip_survey"]

    # 2. Browser: both demographics=True and example_survey enabled -> Demographics FIRST, example_survey SECOND, PAQ after
    set_setting(env, "modules.enabled", ["paq", "example_survey"])
    set_setting(env, "soundwalk.mode", "soundwalk")
    set_setting(env, "stimuli.clips_per_participant", 1)
    set_setting(env, "attention.enabled", False)
    set_setting(env, "interface.demographics", True)
    set_setting(env, "interface.listening_situation", False)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(f"{env['url']}/?c=TSTGCODE&lang=en")
        page.wait_for_selector("#consent")
        page.check("#consent")
        page.click("#go")

        # FIRST: Demographics
        page.wait_for_selector("input[name='age_group']")
        for nm in ("age_group", "gender", "first_language", "sound_expertise", "residence", "site_relation", "participant_type"):
            if page.locator(f"input[name='{nm}']").count():
                page.locator(f"input[name='{nm}']").last.check()
        page.click("#go")

        # SECOND: Short Context Questionnaire (example_survey), before any soundwalk place
        page.wait_for_selector("#survey-form")
        assert page.locator(".location-card").count() == 0
        page.click("input[name='sq_visit_purpose'][value='walk']")
        page.click("input[name='sq_noticed_sounds'][value='birds']")
        page.click("input[name='sq_comfort'][value='4']")
        page.click("#submit")

        # THIRD: PAQ soundwalk place
        page.wait_for_selector(".panel.part #go")
        page.click(".panel.part #go")
        page.wait_for_selector("#go")
        page.click("#go")
        page.wait_for_selector(".location-card")
        browser.close()

    # 3. Demographics=True alone (example_survey unselected) -> Demographics FIRST, then PAQ directly
    set_setting(env, "modules.enabled", ["paq"])
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(f"{env['url']}/?c=TSTGCODE&lang=en")
        page.wait_for_selector("#consent")
        page.check("#consent")
        page.click("#go")

        page.wait_for_selector("input[name='age_group']")
        for nm in ("age_group", "gender", "first_language", "sound_expertise", "residence", "site_relation", "participant_type"):
            if page.locator(f"input[name='{nm}']").count():
                page.locator(f"input[name='{nm}']").last.check()
        page.click("#go")

        page.wait_for_selector("#go")
        page.click("#go")
        page.wait_for_selector(".location-card")
        assert page.locator("#survey-form").count() == 0
        browser.close()


def test_browser_in_progress_multimodule_reload_and_completion_at_deployment(env):
    """Browser regression: pre-deployment [paq, example_survey] mid-PAQ reload still runs example_survey, and mid-example_survey follow-up does not start a second PAQ."""
    set_setting(env, "modules.enabled", ["paq", "example_survey"])
    set_setting(env, "soundwalk.mode", "soundwalk")
    set_setting(env, "stimuli.clips_per_participant", 1)
    set_setting(env, "attention.enabled", False)
    set_setting(env, "interface.demographics", False)
    set_setting(env, "interface.listening_situation", False)

    # Scenario A: mid-PAQ session created before deployment (config_snapshot has [paq, example_survey], no _context_before_sounds)
    pid_a = "P-PREDEPLOY-PAQ"
    snap_a = json.dumps({
        "study": {"config_version": "1", "languages": ["en", "de"], "default_language": "en",
                  "environment_source": "real", "environment_indoor": "outdoor", "study_type": "field"},
        "stimuli": {"clips_per_participant": 1, "randomise_order": False, "require_full_play": False, "clip_duration_s": 2, "volume_seconds": 1},
        "paq": {"response_format": "items", "item_order": "fixed"},
        "soundwalk": {"mode": "soundwalk", "gps_enabled": False, "gps_accuracy_min_m": 50},
        "attention": {"enabled": False, "n_repeats": 0, "min_gap": 1},
        "modules": {"enabled": ["paq", "example_survey"]},
    })
    with sqlite3.connect(env["db"]) as c:
        c.execute(
            "INSERT INTO participants (participant_id, person_id, access_code, language, started_at, config_version, config_snapshot) "
            "VALUES (?, ?, 'TSTGCODE', 'en', '2026-01-01T00:00:00Z', '1', ?)",
            (pid_a, pid_a, snap_a),
        )
        c.execute(
            "INSERT INTO presentations (participant_id, order_index, clip_id, is_repeat, item_order) "
            "VALUES (?, 1, 1, 0, ?)",
            (pid_a, json.dumps(["pleasant", "chaotic", "vibrant", "uneventful", "calm", "annoying", "eventful", "monotonous"])),
        )

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(f"{env['url']}/?c=TSTGCODE&lang=en")
        page.wait_for_selector("#consent")
        page.evaluate(f"localStorage.setItem('paq_pid', {json.dumps(pid_a)}); localStorage.setItem('paq_person', {json.dumps(pid_a)});")
        page.reload()
        page.wait_for_selector("#yes")
        page.click("#yes")
        page.wait_for_selector("#paq")
        for k in ["pleasant", "chaotic", "vibrant", "uneventful", "calm", "annoying", "eventful", "monotonous"]:
            page.check(f"input[name='{k}'][value='4']")
        page.click("#submit")
        # Must advance to example_survey instead of skipping it!
        page.wait_for_selector(".panel.part #go")
        page.click(".panel.part #go")
        page.wait_for_selector("#survey-form")
        page.click("input[name='sq_visit_purpose'][value='walk']")
        page.click("input[name='sq_noticed_sounds'][value='birds']")
        page.click("input[name='sq_comfort'][value='4']")
        page.click("#submit")
        page.wait_for_function("document.body.innerText.includes('Thank you')")
        browser.close()

    # Scenario B: mid-example_survey follow-up after PAQ already finished before deployment
    pid_b_paq = "P-PREDEPLOY-PAQ-DONE"
    pid_b_surv = "P-PREDEPLOY-SURV-MID"
    with sqlite3.connect(env["db"]) as c:
        c.execute(
            "INSERT INTO participants (participant_id, person_id, access_code, language, started_at, finished_at, stop_reason, config_version, config_snapshot) "
            "VALUES (?, ?, 'TSTGCODE', 'en', '2026-01-01T00:00:00Z', '2026-01-01T00:05:00Z', 'completed', '1', '{}')",
            (pid_b_paq, pid_b_paq),
        )
        c.execute(
            "INSERT INTO survey_sessions (participant_id, module_id, person_id, access_code, language, started_at, config_version) "
            "VALUES (?, 'example_survey', ?, 'TSTGCODE', 'en', '2026-01-01T00:06:00Z', '1')",
            (pid_b_surv, pid_b_paq),
        )

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(f"{env['url']}/?c=TSTGCODE&lang=en")
        page.wait_for_selector("#consent")
        page.evaluate(f"localStorage.setItem('paq_pid', {json.dumps(pid_b_surv)}); localStorage.setItem('paq_person', {json.dumps(pid_b_paq)});")
        page.reload()
        page.wait_for_selector("#yes")
        page.click("#yes")
        page.wait_for_selector("#survey-form")
        page.click("input[name='sq_visit_purpose'][value='rest']")
        page.click("input[name='sq_noticed_sounds'][value='water']")
        page.click("input[name='sq_comfort'][value='5']")
        page.click("#submit")
        # Must finish directly without triggering a second PAQ!
        page.wait_for_function("document.body.innerText.includes('Thank you')")
        assert page.locator("#paq").count() == 0
        browser.close()
