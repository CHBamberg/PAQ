"""API, admin, and report tests for the Soundwalk/Clip mode switch and standalone surveys (F8)."""
from __future__ import annotations

import csv
import http.cookiejar
import io
import json
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request

import pytest

TESTGRP = "TSTG-CODE"
PASSWORD = "secret-pw"


def call(env, route, method="GET", body=None, **query):
    q = urllib.parse.urlencode({"r": route, **query})
    req = urllib.request.Request(
        f"{env['url']}/api.php?{q}",
        method=method,
        headers={"Content-Type": "application/json"},
        data=json.dumps(body).encode() if body is not None else None,
    )
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def sql(env, q, *args):
    c = sqlite3.connect(env["db"])
    try:
        rows = c.execute(q, args).fetchall()
        c.commit()
        return rows
    finally:
        c.close()


def set_setting(env, key, val):
    sql(env, "INSERT OR REPLACE INTO settings (skey, svalue, updated_at) VALUES (?, ?, '2026-01-01T00:00:00Z')", key, json.dumps(val))


def clear_setting(env, key):
    sql(env, "DELETE FROM settings WHERE skey = ?", key)


def admin_opener(env):
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    data = urllib.parse.urlencode({"password": PASSWORD}).encode()
    op.open(urllib.request.Request(f"{env['url']}/admin.php", data=data, method="POST")).read()
    return op


def admin_get(op, env, path):
    with op.open(f"{env['url']}{path}") as r:
        return r.status, r.read().decode("utf-8-sig")


def admin_post(op, env, path, fields):
    data = urllib.parse.urlencode(fields, doseq=True).encode()
    with op.open(urllib.request.Request(f"{env['url']}{path}", data=data, method="POST")) as r:
        return r.status, r.read().decode("utf-8-sig")


def csrf_of(html):
    m = re.search(r'name="csrf"\s+value="([^"]+)"', html)
    assert m, "CSRF token not found"
    return m.group(1)


@pytest.fixture(scope="module", autouse=True)
def setup_clips(env):
    sql(env, "DELETE FROM clip_use")
    for i in range(1, 5):
        sql(env, "UPDATE clips SET label = ? WHERE clip_id = ?", f"Stop {i} Park", i)
        sql(env, "INSERT INTO clip_use (clip_id, module_id) VALUES (?, 'paq')", i)
    yield
    set_setting(env, "modules.enabled", ["paq"])
    for k in [
        "soundwalk.mode",
        "soundwalk.gps_enabled",
        "soundwalk.gps_accuracy_min_m",
        "stimuli.require_full_play",
    ]:
        clear_setting(env, k)


def start_session(env, module="paq"):
    s, r = call(env, "session", "POST", {
        "language": "en",
        "access_code": TESTGRP,
        "module": module,
        "listening_device": "headphones",
        "listening_environment": "quiet",
        "age_group": "25-34",
        "gender": "na",
        "first_language": "en",
        "sound_expertise": "hobby",
        "residence": "city",
    })
    assert s == 200, r
    return r


def test_core_settings_and_gps_consent_texts():
    with open("private/modules/core/module.json", encoding="utf-8") as f:
        core = json.load(f)
    keys = {s["key"] for s in core["settings"]}
    assert {"soundwalk.mode", "soundwalk.gps_enabled", "soundwalk.gps_accuracy_min_m"} <= keys
    for lang in ["en", "de"]:
        with open(f"private/modules/core/texts/{lang}.json", encoding="utf-8") as f:
            tx = json.load(f)
        assert tx.get("soundwalk_gps_consent")


def test_default_clip_mode_unchanged(env):
    clear_setting(env, "soundwalk.mode")
    s, cfg = call(env, "config", c=TESTGRP)
    assert s == 200
    assert cfg["soundwalk_mode"] == "clip"
    assert cfg["gps_enabled"] is False
    res = start_session(env, "paq")
    assert res["soundwalk_mode"] == "clip"
    assert res["volume_url"] is not None


def test_soundwalk_mode_paq_no_volume_no_play_events_forced_iso_and_gps(env):
    set_setting(env, "modules.enabled", ["paq"])
    set_setting(env, "soundwalk.mode", "soundwalk")
    set_setting(env, "soundwalk.gps_enabled", True)
    set_setting(env, "soundwalk.gps_accuracy_min_m", 50.0)
    set_setting(env, "stimuli.require_full_play", True)

    s, cfg = call(env, "config", c=TESTGRP)
    assert s == 200
    assert cfg["soundwalk_mode"] == "soundwalk"
    assert cfg["gps_enabled"] is True

    res = start_session(env, "paq")
    pid = res["participant_id"]
    assert res["soundwalk_mode"] == "soundwalk"
    assert res["volume_url"] is None

    row = sql(env, "SELECT environment_source, study_type FROM participants WHERE participant_id = ?", pid)[0]
    assert row == ("real", "field")

    # Next item has soundwalk_mode='soundwalk' and clip label
    nxt = call(env, "next", pid=pid)[1]["item"]
    assert nxt["soundwalk_mode"] == "soundwalk"
    assert nxt["label"].startswith("Stop ")

    # POST play is ignored (0 play_events recorded)
    sp, _ = call(env, "play", "POST", {"participant_id": pid, "presentation_id": nxt["presentation_id"], "event": "play", "at_ms": 0})
    assert sp == 200
    assert sql(env, "SELECT COUNT(*) FROM play_events WHERE presentation_id = ?", nxt["presentation_id"])[0][0] == 0

    # POST response succeeds without play events and stores valid GPS
    ratings = {k: 4 for k in ["pleasant", "vibrant", "eventful", "chaotic", "annoying", "monotonous", "uneventful", "calm"]}
    sr, _ = call(env, "response", "POST", {
        "participant_id": pid,
        "presentation_id": nxt["presentation_id"],
        "ratings": ratings,
        "noticed_sounds": ["birds"],
        "comfort": 4,
        "language": "en",
        "rt_ms": 1100,
        "gps": {"latitude": 49.8988, "longitude": 10.9028, "accuracy_m": 15.0, "timestamp": "2026-01-01T10:00:00Z"},
    })
    assert sr == 200

    # Poor GPS accuracy (> 50m) is discarded, rating still succeeds
    nxt2 = call(env, "next", pid=pid)[1]["item"]
    sr2, _ = call(env, "response", "POST", {
        "participant_id": pid,
        "presentation_id": nxt2["presentation_id"],
        "ratings": ratings,
        "noticed_sounds": ["birds"],
        "comfort": 4,
        "language": "en",
        "rt_ms": 950,
        "gps": {"latitude": 49.9, "longitude": 10.9, "accuracy_m": 150.0, "timestamp": "2026-01-01T10:01:00Z"},
    })
    assert sr2 == 200

    g1 = sql(env, "SELECT latitude, longitude, accuracy_m, gps_timestamp FROM ratings WHERE presentation_id = ?", nxt["presentation_id"])[0]
    assert g1 == (pytest.approx(49.8988), pytest.approx(10.9028), pytest.approx(15.0), "2026-01-01T10:00:00Z")
    g2 = sql(env, "SELECT latitude, longitude, accuracy_m, gps_timestamp FROM ratings WHERE presentation_id = ?", nxt2["presentation_id"])[0]
    assert g2 == (None, None, None, None)

    op = admin_opener(env)
    _, r_csv = admin_get(op, env, "/report.php?download=ratings&include_test=1")
    rows = [r for r in csv.DictReader(io.StringIO(r_csv)) if r["participant_id"] == pid]
    assert len(rows) == 2
    assert float(rows[0]["latitude"]) == pytest.approx(49.8988)
    assert rows[1]["latitude"] == ""

    _, p_csv = admin_get(op, env, "/report.php?download=participants&include_test=1")
    p_rows = [r for r in csv.DictReader(io.StringIO(p_csv)) if r["participant_id"] == pid]
    assert p_rows[0]["environment_source"] == "real"
    assert p_rows[0]["study_type"] == "field"


def test_survey_module_works_without_recordings_and_exports_gps(env):
    # Enable a standalone survey module in admin WITHOUT any clips assigned to it
    mod_dir = env["priv"] / "modules" / "custom_sw_survey"
    (mod_dir / "texts").mkdir(parents=True, exist_ok=True)
    (mod_dir / "module.json").write_text(json.dumps({
        "id": "custom_sw_survey",
        "name": "Custom Soundwalk Survey",
        "short_name": "CustomSW",
        "kind": "survey",
        "status": "ready",
        "default_enabled": False,
        "order": 35,
        "content": ["texts"],
        "questions": [
            {"id": "visit_purpose", "type": "single", "required": True, "options": ["walk", "other"]},
            {"id": "noticed_sounds", "type": "multiple", "required": True, "options": ["birds", "water"]},
            {"id": "comfort", "type": "scale", "required": True, "points": 5},
            {"id": "notes", "type": "text", "required": False, "multiline": True, "max_length": 500},
        ],
    }), encoding="utf-8")
    (mod_dir / "texts" / "en.json").write_text(json.dumps({
        "custom_sw_survey_title": "Custom SW",
        "custom_sw_survey_intro": "Intro",
        "custom_sw_survey_q_visit_purpose": "Purpose?",
        "custom_sw_survey_q_visit_purpose_walk": "Walk",
        "custom_sw_survey_q_visit_purpose_other": "Other",
        "custom_sw_survey_q_noticed_sounds": "Sounds?",
        "custom_sw_survey_q_noticed_sounds_birds": "Birds",
        "custom_sw_survey_q_noticed_sounds_water": "Water",
        "custom_sw_survey_q_comfort": "Comfort?",
        "custom_sw_survey_q_comfort_low": "Low",
        "custom_sw_survey_q_comfort_high": "High",
        "custom_sw_survey_q_notes": "Notes",
    }), encoding="utf-8")
    sql(env, "DELETE FROM clip_use WHERE module_id = 'custom_sw_survey'")
    op = admin_opener(env)
    _, mod_page = admin_get(op, env, "/admin.php?tab=modules")
    csrf = csrf_of(mod_page)
    st, saved = admin_post(op, env, "/admin.php?tab=modules", {
        "csrf": csrf,
        "action": "save_modules",
        "modules[]": ["custom_sw_survey"],
        "order[custom_sw_survey]": "1",
    })
    assert st == 200
    assert "Modules saved: custom_sw_survey" in saved

    set_setting(env, "soundwalk.mode", "soundwalk")
    set_setting(env, "soundwalk.gps_enabled", True)

    res = start_session(env, "custom_sw_survey")
    pid = res["participant_id"]
    assert res["volume_url"] is None
    assert res["soundwalk_mode"] == "soundwalk"

    nxt = call(env, "next", pid=pid)[1]
    assert nxt["done"] is False
    assert nxt["item"]["standalone"] is True
    assert nxt["item"]["presentation_id"] is None

    # Answer the standalone survey with GPS
    sr, rr = call(env, "response", "POST", {
        "participant_id": pid,
        "answers": {
            "visit_purpose": "walk",
            "noticed_sounds": ["birds"],
            "comfort": 4,
            "notes": "Quiet park stop",
        },
        "gps": {"latitude": 49.891, "longitude": 10.899, "accuracy_m": 8.0, "timestamp": "2026-01-01T11:00:00Z"},
    })
    assert sr == 200, rr
    assert rr["done"] is True

    # Verify wide and long survey CSVs include GPS and environment_source=real, study_type=field
    _, s_csv = admin_get(op, env, "/report.php?download=survey&module=custom_sw_survey&include_test=1")
    s_rows = [r for r in csv.DictReader(io.StringIO(s_csv)) if r["participant_id"] == pid]
    assert len(s_rows) == 1
    assert s_rows[0]["environment_source"] == "real"
    assert s_rows[0]["study_type"] == "field"
    assert float(s_rows[0]["latitude"]) == pytest.approx(49.891)
    assert s_rows[0]["notes"] == "Quiet park stop"

    _, sl_csv = admin_get(op, env, "/report.php?download=survey_long&include_test=1")
    sl_rows = [r for r in csv.DictReader(io.StringIO(sl_csv)) if r["participant_id"] == pid]
    assert len(sl_rows) == 4
    assert float(sl_rows[0]["latitude"]) == pytest.approx(49.891)


def test_group_setting_soundwalk_via_admin_and_open_access_preserves_code(env):
    """Saving soundwalk.mode=soundwalk on a group in Admin applies to that group even when require_code=false."""
    clear_setting(env, "soundwalk.mode")
    set_setting(env, "modules.enabled", ["paq"])
    op = admin_opener(env)
    _, g_page = admin_get(op, env, "/admin.php?tab=groups&code=TSTGCODE&part=settings")
    csrf = csrf_of(g_page)
    st, saved = admin_post(op, env, "/admin.php?tab=groups", {
        "csrf": csrf,
        "action": "group_settings",
        "code": "TSTGCODE",
        "study__languages[]": ["de", "en", "it"],
        "soundwalk__mode": "soundwalk",
    })
    assert st == 200
    assert "Group settings saved" in saved, saved

    # Group TSTGCODE gets soundwalk, while another group (OPENCODE) stays in clip mode
    assert call(env, "config", c="TSTGCODE")[1]["soundwalk_mode"] == "soundwalk"
    assert call(env, "config", c="OPENCODE")[1]["soundwalk_mode"] == "clip"

    # Even when access.require_code = false, access_code is preserved on session so GET next stays in soundwalk mode
    set_setting(env, "access.require_code", False)
    try:
        res = start_session(env, "paq")
        assert res["soundwalk_mode"] == "soundwalk"
        assert res["volume_url"] is None
        nxt = call(env, "next", pid=res["participant_id"])[1]["item"]
        assert nxt["soundwalk_mode"] == "soundwalk"
    finally:
        clear_setting(env, "access.require_code")
        sql(env, "DELETE FROM group_settings WHERE gcode = 'TSTGCODE'")


def test_open_access_rejects_invalid_expired_exhausted_codes_and_allows_anonymous(env):
    """When require_code=false, anonymous sessions succeed, while invalid/expired/used_up codes are rejected across PAQ/RGT/survey."""
    set_setting(env, "access.require_code", False)
    clear_setting(env, "soundwalk.mode")
    for i in range(1, 5):
        sql(env, "INSERT OR IGNORE INTO clip_use (clip_id, module_id) VALUES (?, 'rgt')", i)
    sql(env, "INSERT OR IGNORE INTO clip_use (clip_id, module_id) VALUES (1, 'example_survey')")
    # Add a 1-use code that is already exhausted by a prior session
    with open(env["priv"] / "access_codes.csv", "a", encoding="utf-8") as f:
        f.write("ONCECODE,1,,once\n")
    try:
        set_setting(env, "modules.enabled", ["paq"])
        # Use up ONCECODE once
        s1, r1 = call(env, "session", "POST", {"language": "en", "access_code": "ONCE-CODE", "module": "paq"})
        assert s1 == 200, r1

        for mod in ["paq", "rgt"]:
            set_setting(env, "modules.enabled", [mod])
            # 1. Legitimate anonymous session (no access_code) succeeds with NULL access_code
            sa, ra = call(env, "session", "POST", {"language": "en", "module": mod})
            assert sa == 200, (mod, ra)

            # 2. Invalid code rejected
            si, ri = call(env, "session", "POST", {"language": "en", "access_code": "BOGUS-CODE", "module": mod})
            assert si == 403 and ri["detail"] == "access_code_invalid", (mod, si, ri)

            # 3. Expired code rejected
            se, re_ = call(env, "session", "POST", {"language": "en", "access_code": "OLDCODE1", "module": mod})
            assert se == 403 and re_["detail"] == "access_code_expired", (mod, se, re_)

            # 4. Exhausted code rejected
            su, ru = call(env, "session", "POST", {"language": "en", "access_code": "ONCECODE", "module": mod})
            assert su == 403 and ru["detail"] == "access_code_used_up", (mod, su, ru)

        # 5. follow_up_person rejects cross-group / anonymous-to-group escalation
        set_setting(env, "modules.enabled", ["paq", "example_survey"])
        sa, ra = call(env, "session", "POST", {"language": "en", "module": "paq"})
        assert sa == 200
        sql(env, "UPDATE participants SET finished_at = '2026-01-01T00:00:00Z', stop_reason = 'completed' WHERE participant_id = ?", ra["participant_id"])
        sf, rf = call(env, "session", "POST", {"language": "en", "module": "example_survey", "person_id": ra["participant_id"], "access_code": TESTGRP})
        assert sf == 403 and rf["detail"] == "invalid follow-up"
    finally:
        clear_setting(env, "access.require_code")
        sql(env, "DELETE FROM clip_use WHERE module_id IN ('rgt', 'example_survey')")
        set_setting(env, "modules.enabled", ["paq"])
