"""Comprehensive tests for Short Context Questionnaire redesign:
- Standalone example_survey retired for new sessions, historical resume & export preserved
- visit_purpose moved to listening-situation intake (and NULL when disabled)
- noticed_sounds, comfort, optional notes moved into PAQ (clips, soundwalk, circumplex, repeats)
- EN/DE/IT translations, CSV exports, PAQ-off, SQLite migration & MySQL schema parity
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import sqlite3
import subprocess
from pathlib import Path

from playwright.sync_api import sync_playwright

from test_questionnaires import admin, call, csrf_token, set_setting

TESTGRP = "TSTGCODE"


def _read_csv(raw_bytes: bytes) -> list[dict[str, str]]:
    text = raw_bytes.decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(text)))


def test_example_survey_retired_for_new_sessions_but_resumable_and_exportable(env):
    """New example_survey sessions are rejected, while historical in-progress sessions resume and export."""
    set_setting(env, "modules.enabled", ["example_survey", "paq"])
    # 1. Public config & new session rejection
    s, cfg = call(env, f"config&c={TESTGRP}")
    assert s == 200
    assert "example_survey" not in cfg["modules"], cfg["modules"]

    s_new, r_new = call(env, "session", "POST", {"language": "en", "access_code": TESTGRP, "module": "example_survey"})
    assert s_new in (400, 403), (s_new, r_new)

    # Admin shows "retired"
    op = admin(env)
    mod_html = op.open(f"{env['url']}/admin.php?tab=modules").read().decode()
    assert "retired" in mod_html

    # 2. Historical pre-upgrade in-progress example_survey session can resume in browser & export
    hist_pid = "P-HIST-EX1"
    with sqlite3.connect(env["db"]) as c:
        c.execute(
            """INSERT INTO survey_sessions
               (participant_id, module_id, person_id, access_code, language, started_at, environment_source, study_type)
               VALUES (?, 'example_survey', ?, ?, 'en', '2026-01-01T10:00:00Z', 'recorded', 'laboratory')""",
            (hist_pid, hist_pid, TESTGRP),
        )
    # Even when no modules are enabled (or only paq), returning participant with hist_pid resumes example_survey!
    set_setting(env, "modules.enabled", [])
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(f"{env['url']}/?c={TESTGRP}&lang=en")
        page.evaluate(f"localStorage.setItem('paq_pid', '{hist_pid}'); localStorage.setItem('paq_person', '{hist_pid}');")
        page.reload()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.wait_for_selector("#yes")
        page.click("#yes")
        try:
            page.wait_for_selector("#survey-form", timeout=5000)
        except Exception as e:
            raise AssertionError(f"No #survey-form: errors={errors}, body={page.inner_text('body')!r}") from e
        page.click("input[name='sq_visit_purpose'][value='rest']")
        page.click("input[name='sq_noticed_sounds'][value='water']")
        page.click("input[name='sq_comfort'][value='5']")
        page.fill("#sq-notes", "Historical session note")
        page.click("#submit")
        try:
            page.wait_for_function("document.body.innerText.includes('Thank you')", timeout=5000)
        except Exception as e:
            raise AssertionError(f"No Thank you: errors={errors}, body={page.inner_text('body')!r}") from e
        browser.close()

    # Export historical example_survey CSV and verify no duplicate headers (raw csv.reader, not DictReader)
    raw = op.open(f"{env['url']}/report.php?download=survey&module=example_survey&include_test=1").read()
    parsed = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
    header = parsed[0]
    assert len(header) == len(set(header)), f"Duplicate CSV headers: {header}"
    assert "intake_visit_purpose" in header and "visit_purpose" in header, header
    rows = [dict(zip(header, r)) for r in parsed[1:]]
    hist_rows = [r for r in rows if r["participant_id"] == hist_pid]
    assert len(hist_rows) == 1
    assert hist_rows[0]["intake_visit_purpose"] == ""
    assert hist_rows[0]["visit_purpose"] == "rest"
    assert hist_rows[0]["noticed_sounds"] == "water"
    assert hist_rows[0]["comfort"] == "5"
    assert hist_rows[0]["notes"] == "Historical session note"


def test_pre_deploy_example_survey_followup_reload_does_not_duplicate_paq(env):
    """Reloading mid-example_survey follow-up after PAQ finished and example_survey removed from modules.enabled does NOT start a second PAQ."""
    set_setting(env, "modules.enabled", ["paq"])
    set_setting(env, "soundwalk.mode", "soundwalk")
    paq_done = "P-PRE-PAQ1"
    ex_mid = "P-PRE-EX1"
    with sqlite3.connect(env["db"]) as c:
        c.execute(
            """INSERT INTO participants (participant_id, person_id, access_code, language, started_at, finished_at, stop_reason, config_version, config_snapshot)
               VALUES (?, ?, ?, 'en', '2026-01-01T00:00:00Z', '2026-01-01T00:05:00Z', 'completed', '1', '{}')""",
            (paq_done, paq_done, TESTGRP),
        )
        c.execute(
            """INSERT INTO survey_sessions (participant_id, module_id, person_id, access_code, language, started_at, config_version)
               VALUES (?, 'example_survey', ?, ?, 'en', '2026-01-01T00:06:00Z', '1')""",
            (ex_mid, paq_done, TESTGRP),
        )
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(f"{env['url']}/?c={TESTGRP}&lang=en")
        page.evaluate(f"localStorage.setItem('paq_pid', '{ex_mid}'); localStorage.setItem('paq_person', '{paq_done}');")
        page.reload()
        page.wait_for_selector("#yes")
        page.click("#yes")
        page.wait_for_selector("#survey-form")
        page.click("input[name='sq_visit_purpose'][value='rest']")
        page.click("input[name='sq_noticed_sounds'][value='water']")
        page.click("input[name='sq_comfort'][value='5']")
        page.click("#submit")
        page.wait_for_function("document.body.innerText.includes('Thank you')", timeout=5000)
        assert page.locator("#paq").count() == 0
        browser.close()
    with sqlite3.connect(env["db"]) as c:
        assert c.execute("SELECT COUNT(*) FROM participants").fetchone()[0] == 1
    # Crafted duplicate follow-up API call after example_survey is already completed must be rejected (409)
    s_dup, r_dup = call(env, "session", "POST", {
        "module": "example_survey", "language": "en", "access_code": TESTGRP, "person_id": paq_done,
    })
    assert s_dup == 409, (s_dup, r_dup)


def test_new_post_deploy_custom_survey_reload_does_not_resurrect_example_survey(env):
    """NEW post-deploy custom survey session with settings still listing retired example_survey never resurrects example_survey on reload or follow-up."""
    mod_dir = env["priv"] / "modules" / "custom_new_survey"
    (mod_dir / "texts").mkdir(parents=True, exist_ok=True)
    (mod_dir / "module.json").write_text(json.dumps({
        "id": "custom_new_survey",
        "name": "Custom New Survey",
        "short_name": "CustomNew",
        "kind": "survey",
        "status": "ready",
        "default_enabled": False,
        "order": 35,
        "content": ["texts"],
        "questions": [{"id": "q1", "type": "text", "required": True, "max_length": 100}],
    }), encoding="utf-8")
    (mod_dir / "texts" / "en.json").write_text(json.dumps({
        "custom_new_survey_title": "Custom New",
        "custom_new_survey_q_q1": "Question 1?",
    }), encoding="utf-8")

    set_setting(env, "modules.enabled", ["custom_new_survey", "example_survey"])
    set_setting(env, "soundwalk.mode", "soundwalk")
    set_setting(env, "interface.demographics", False)
    set_setting(env, "interface.listening_situation", False)

    # 1. API: start new custom_new_survey session, check GET state does NOT include example_survey, and follow-up POST session for example_survey is 403
    s, sr = call(env, "session", "POST", {"module": "custom_new_survey", "language": "en", "access_code": TESTGRP})
    assert s == 200, sr
    pid = sr["participant_id"]
    s_st, st = call(env, f"state&pid={pid}")
    assert s_st == 200
    assert "example_survey" not in st.get("session_modules", []), st
    # Finish custom_new_survey
    s_ok, r_ok = call(env, "response", "POST", {"participant_id": pid, "answers": {"q1": "ok"}})
    assert s_ok == 200 and r_ok["done"] is True
    # Attempting retired example_survey follow-up from this post-deploy person_id MUST be rejected (403)
    s_fu, r_fu = call(env, "session", "POST", {"module": "example_survey", "language": "en", "access_code": TESTGRP, "person_id": pid})
    assert s_fu in (400, 403), (s_fu, r_fu)

    # 2. Browser: start custom_new_survey, reload mid-survey, complete -> finishes at Thank you without resurrecting example_survey
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(f"{env['url']}/?c={TESTGRP}&lang=en")
        page.wait_for_selector("#consent")
        page.check("#consent")
        page.click("#go")
        page.wait_for_selector("#survey-form")
        page.reload()
        page.wait_for_selector("#yes")
        page.click("#yes")
        page.wait_for_selector("#survey-form")
        page.fill("#sq-q1", "Browser answer")
        page.click("#submit")
        page.wait_for_function("document.body.innerText.includes('Thank you')", timeout=5000)
        assert page.locator("input[name='sq_visit_purpose']").count() == 0
        browser.close()


def test_visit_purpose_in_listening_situation_and_disabled_config(env):
    """visit_purpose is required in listening-situation intake, exported in CSV, and NULL when disabled."""
    set_setting(env, "modules.enabled", ["paq"])
    set_setting(env, "interface.demographics", False)
    set_setting(env, "interface.listening_situation", True)
    set_setting(env, "attention.enabled", False)
    set_setting(env, "stimuli.clips_per_participant", 1)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(f"{env['url']}/?c={TESTGRP}&lang=en")
        page.wait_for_selector("#consent")
        page.check("#consent")
        page.click("#go")
        page.wait_for_selector("input[name='device']")
        page.click("input[name='device'][value='headphones']")
        page.click("input[name='env'][value='quiet']")
        # Missing visit_purpose blocks proceeding
        page.click("#go")
        page.wait_for_selector("#msg:not([hidden])")
        page.click("input[name='visit_purpose'][value='commute']")
        page.click("#go")
        page.wait_for_function("Boolean(localStorage.getItem('paq_pid'))")
        pid = page.evaluate("localStorage.getItem('paq_pid')")
        assert pid
        browser.close()

    with sqlite3.connect(env["db"]) as c:
        vp = c.execute("SELECT visit_purpose FROM participants WHERE participant_id = ?", (pid,)).fetchone()[0]
    assert vp == "commute"

    op = admin(env)
    part_rows = _read_csv(op.open(f"{env['url']}/report.php?download=participants&include_test=1").read())
    match = [r for r in part_rows if r["participant_id"] == pid]
    assert match and match[0]["visit_purpose"] == "commute"

    # Disabled listening_situation -> visit_purpose is NULL
    set_setting(env, "interface.listening_situation", False)
    s, res = call(env, "session", "POST", {"language": "en", "access_code": TESTGRP, "module": "paq"})
    assert s == 200
    with sqlite3.connect(env["db"]) as c:
        vp_off = c.execute("SELECT visit_purpose FROM participants WHERE participant_id = ?", (res["participant_id"],)).fetchone()[0]
    assert vp_off is None


def test_paq_context_clips_soundwalk_circumplex_translations_and_exports(env):
    """noticed_sounds, comfort, and optional notes work in clips & soundwalk (items & circumplex), EN/DE/IT, and CSV."""
    set_setting(env, "modules.enabled", ["paq"])
    set_setting(env, "interface.demographics", False)
    set_setting(env, "interface.listening_situation", False)
    set_setting(env, "attention.enabled", False)
    set_setting(env, "stimuli.clips_per_participant", 2)

    # Check EN/DE/IT translations via GET texts
    s, texts = call(env, f"texts&c={TESTGRP}")
    assert s == 200
    for lang, expected_vp, expected_ns in [
        ("en", "What was the main purpose of your visit?", "Which sounds did you notice?"),
        ("de", "Was war der Hauptgrund Ihres Besuchs?", "Welche Geräusche haben Sie wahrgenommen?"),
        ("it", "Qual era lo scopo principale della tua visita?", "Quali suoni hai notato?"),
    ]:
        assert texts[lang]["visit_purpose_q"] == expected_vp
        assert texts[lang]["paq_noticed_sounds"] == expected_ns
        assert texts[lang]["paq_notes"]

    # 1. Soundwalk + items format in browser (clip 1 blank notes, clip 2 typed notes)
    set_setting(env, "soundwalk.mode", "soundwalk")
    set_setting(env, "paq.response_format", "items")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(f"{env['url']}/?c={TESTGRP}&lang=de")
        page.wait_for_selector("#consent")
        page.check("#consent")
        page.click("#go")
        page.wait_for_selector("#go")
        page.click("#go")
        pid = page.evaluate("localStorage.getItem('paq_pid')")

        # Clip 1: missing noticed_sounds -> validation error
        page.wait_for_selector("#paq")
        for k in ["pleasant", "chaotic", "vibrant", "uneventful", "calm", "annoying", "eventful", "monotonous"]:
            page.check(f"input[name='{k}'][value='4']")
        page.click("#submit")
        page.wait_for_selector("#msg:not([hidden])")

        # Select noticed_sounds, missing comfort -> validation error
        page.check("input[name='paq_noticed_sounds'][value='traffic']")
        page.check("input[name='paq_noticed_sounds'][value='birds']")
        page.click("#submit")
        page.wait_for_selector("#msg:not([hidden])")

        # Select comfort, leave notes whitespace -> stored as NULL
        page.check("input[name='paq_comfort'][value='3']")
        page.fill("#paq-notes", "   \n ")
        page.click("#submit")

        # Clip 2: typed UTF-8 notes
        page.wait_for_function("document.querySelector('#paq') && document.querySelectorAll('#paq input:checked').length === 0")
        for k in ["pleasant", "chaotic", "vibrant", "uneventful", "calm", "annoying", "eventful", "monotonous"]:
            page.check(f"input[name='{k}'][value='5']")
        page.check("input[name='paq_noticed_sounds'][value='water']")
        page.check("input[name='paq_comfort'][value='5']")
        page.fill("#paq-notes", "Vögel & \"Wasser\"\nPlatz 2")
        page.click("#submit")
        page.wait_for_function("document.body.innerText.includes('Vielen Dank')", timeout=5000)
        browser.close()

    with sqlite3.connect(env["db"]) as c:
        rows = c.execute(
            """SELECT p.order_index, r.noticed_sounds, r.comfort, r.notes
               FROM presentations p JOIN ratings r ON r.presentation_id = p.presentation_id
               WHERE p.participant_id = ? ORDER BY p.order_index""",
            (pid,),
        ).fetchall()
    assert rows == [
        (1, '["traffic","birds"]', 3, None),
        (2, '["water"]', 5, 'Vögel & "Wasser"\nPlatz 2'),
    ], rows

    op = admin(env)
    csv_rows = [r for r in _read_csv(op.open(f"{env['url']}/report.php?download=ratings&include_test=1").read()) if r["participant_id"] == pid]
    assert len(csv_rows) == 2
    assert csv_rows[0]["noticed_sounds"] == "traffic|birds" and csv_rows[0]["comfort"] == "3" and csv_rows[0]["notes"] == ""
    assert csv_rows[1]["noticed_sounds"] == "water" and csv_rows[1]["comfort"] == "5" and csv_rows[1]["notes"] == 'Vögel & "Wasser"\nPlatz 2'

    # 2. Clips + circumplex format API validation
    set_setting(env, "soundwalk.mode", "clip")
    set_setting(env, "paq.response_format", "circumplex")
    set_setting(env, "stimuli.clips_per_participant", 1)
    s, res = call(env, "session", "POST", {"language": "en", "access_code": TESTGRP, "module": "paq"})
    assert s == 200
    pid2 = res["participant_id"]
    nxt = call(env, f"next&pid={pid2}")[1]["item"]
    s_bad, _ = call(env, "response", "POST", {
        "participant_id": pid2, "presentation_id": nxt["presentation_id"],
        "iso_pleasant": 0.5, "iso_eventful": -0.2, "noticed_sounds": [], "comfort": 4,
    })
    assert s_bad == 400
    s_ok, r_ok = call(env, "response", "POST", {
        "participant_id": pid2, "presentation_id": nxt["presentation_id"],
        "iso_pleasant": 0.5, "iso_eventful": -0.2, "noticed_sounds": ["music"], "comfort": 4, "notes": "Circumplex note",
    })
    assert s_ok == 200 and r_ok["done"] is True, (s_ok, r_ok)


def test_attention_repeats_and_paq_off_behavior(env):
    """Attention repeats collect noticed_sounds/comfort/notes; PAQ-off skips PAQ cleanly."""
    set_setting(env, "modules.enabled", ["paq"])
    set_setting(env, "soundwalk.mode", "soundwalk")
    set_setting(env, "paq.response_format", "items")
    set_setting(env, "stimuli.clips_per_participant", 3)
    set_setting(env, "attention.enabled", True)
    set_setting(env, "attention.repeats", 1)

    s, res = call(env, "session", "POST", {"language": "en", "access_code": TESTGRP, "module": "paq"})
    assert s == 200
    pid = res["participant_id"]
    ratings = {k: 4 for k in ["pleasant", "vibrant", "eventful", "chaotic", "annoying", "monotonous", "uneventful", "calm"]}
    steps = 0
    while True:
        sn, rn = call(env, f"next&pid={pid}")
        assert sn == 200
        if rn.get("done"):
            break
        nxt = rn["item"]
        sr, rr = call(env, "response", "POST", {
            "participant_id": pid, "presentation_id": nxt["presentation_id"],
            "ratings": ratings, "noticed_sounds": ["voices"], "comfort": 4, "notes": f"step {steps + 1}",
        })
        assert sr == 200, (sr, rr)
        steps += 1
        if rr.get("done"):
            break
    assert steps == 4, steps

    # PAQ-off: when paq is disabled, module_enabled is false and PAQ session returns 503
    set_setting(env, "modules.enabled", [])
    s_cfg, cfg = call(env, f"config&c={TESTGRP}")
    assert s_cfg == 200 and cfg["module_enabled"] is False
    s_paq, _ = call(env, "session", "POST", {"language": "en", "access_code": TESTGRP, "module": "paq"})
    assert s_paq == 503


def test_sqlite_migration_and_mysql_schema_parity(env):
    """setup.php migrates an old SQLite DB without losing data, and schema.mysql.sql has matching columns."""
    root = Path(__file__).resolve().parents[1]
    mysql_sql = (root / "private" / "schema.mysql.sql").read_text(encoding="utf-8")
    for col in ["visit_purpose", "noticed_sounds", "comfort", "notes", "config_snapshot"]:
        assert col in mysql_sql, f"Missing {col} in schema.mysql.sql"

    with sqlite3.connect(env["db"]) as c:
        c.execute("INSERT INTO participants (participant_id, language, started_at, config_version, config_snapshot) VALUES ('P-OLD', 'en', '2026-01-01T00:00:00Z', 'v1', '{}')")
        c.execute("ALTER TABLE participants DROP COLUMN visit_purpose")
        c.execute("ALTER TABLE rgt_participants DROP COLUMN visit_purpose")
        c.execute("ALTER TABLE survey_sessions DROP COLUMN visit_purpose")
        c.execute("ALTER TABLE survey_sessions DROP COLUMN config_snapshot")
        c.execute("ALTER TABLE ratings DROP COLUMN noticed_sounds")
        c.execute("ALTER TABLE ratings DROP COLUMN comfort")
        c.execute("ALTER TABLE ratings DROP COLUMN notes")

    cmd = ["php", str(env["priv"] / "setup.php"), "--public-dir", str(env["priv"].parent / "public")]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    assert "visit_purpose" in res.stdout
    assert "ratings.noticed_sounds" in res.stdout
    # Idempotent on second run
    res2 = subprocess.run(cmd, capture_output=True, text=True, check=True)
    assert "visit_purpose added" not in res2.stdout

    with sqlite3.connect(env["db"]) as c:
        for tbl, cols in [
            ("participants", ["visit_purpose"]),
            ("rgt_participants", ["visit_purpose"]),
            ("survey_sessions", ["visit_purpose", "config_snapshot"]),
            ("ratings", ["noticed_sounds", "comfort", "notes"]),
        ]:
            names = {r[1] for r in c.execute(f"PRAGMA table_info({tbl})").fetchall()}
            for col in cols:
                assert col in names, (tbl, col, names)
        assert c.execute("SELECT participant_id FROM participants WHERE participant_id = 'P-OLD'").fetchone() == ("P-OLD",)
