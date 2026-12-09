"""Tests for generic JSON questionnaire modules (kind='survey'): discovery, validation, languages, API, and CSV export."""
from __future__ import annotations

import csv
import http.cookiejar
import io
import json
import re
import sqlite3
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "secret-pw"


def call(env, route, method="GET", body=None):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(f"{env['url']}/api.php?r={route}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())


def set_setting(env, key, value):
    with sqlite3.connect(env["db"]) as c:
        c.execute("DELETE FROM settings WHERE skey = ?", (key,))
        c.execute("INSERT INTO settings (skey, svalue, updated_at) VALUES (?,?,?)", (key, json.dumps(value), "2026-01-01T00:00:00Z"))


def admin(env):
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    op.open(urllib.request.Request(env["url"] + "/admin.php", data=urllib.parse.urlencode({"password": PASSWORD}).encode()))
    return op


def write_survey_module(priv: Path, mod_id: str, manifest: dict, texts: dict[str, dict | str]):
    mdir = priv / "modules" / mod_id
    tdir = mdir / "texts"
    tdir.mkdir(parents=True, exist_ok=True)
    (mdir / "module.json").write_text(json.dumps(manifest), encoding="utf-8")
    for lang, content in texts.items():
        raw = content if isinstance(content, str) else json.dumps(content)
        (tdir / f"{lang}.json").write_text(raw, encoding="utf-8")


def test_discovery_and_missing_invalid_english_rejected(tmp_path):
    """Survey module without complete valid English is not offered and reports meaningful validation errors."""
    priv = tmp_path / "private"
    (priv / "modules").mkdir(parents=True)

    # Missing en.json
    write_survey_module(priv, "no_en", {
        "id": "no_en", "name": "No EN", "kind": "survey", "status": "ready",
        "questions": [{"id": "q1", "type": "text"}],
    }, {"de": {"no_en_title": "Titel", "no_en_q_q1": "Frage"}})

    # Incomplete en.json (missing option label)
    write_survey_module(priv, "bad_en", {
        "id": "bad_en", "name": "Bad EN", "kind": "survey", "status": "ready",
        "questions": [{"id": "q1", "type": "single", "options": ["a", "b"]}],
    }, {"en": {"bad_en_title": "Title", "bad_en_q_q1": "Pick", "bad_en_q_q1_a": "A"}})

    php = f"require {json.dumps(str(ROOT / 'private/lib/platform.php'))}; echo json_encode(platform_modules({json.dumps(str(priv))}));"
    mods = json.loads(subprocess.run(["php", "-r", php], capture_output=True, text=True, check=True).stdout)

    assert mods["no_en"]["status"] == "invalid"
    assert not mods["no_en"]["_survey"]["valid"]
    assert any("texts/en.json: missing file" in e for e in mods["no_en"]["_survey"]["errors"])

    assert mods["bad_en"]["status"] == "invalid"
    assert not mods["bad_en"]["_survey"]["valid"]
    assert any("bad_en_q_q1_b" in e for e in mods["bad_en"]["_survey"]["errors"])


def test_incomplete_other_language_skipped_and_new_language_works(env):
    """Valid English + incomplete de skips de; adding complete fr works with study.languages without code changes."""
    write_survey_module(env["priv"], "custom_q", {
        "id": "custom_q", "name": "Custom Q", "kind": "survey", "status": "ready", "default_enabled": False,
        "questions": [{"id": "q1", "type": "text"}],
    }, {
        "en": {"custom_q_title": "English Title", "custom_q_q_q1": "Question 1"},
        "de": {"custom_q_title": "Nur Titel"},  # missing custom_q_q_q1 -> must NOT be offered
        "fr": {"custom_q_title": "Titre FR", "custom_q_q_q1": "Question 1 FR"},
    })
    set_setting(env, "modules.enabled", ["custom_q"])
    # Update temp config.ini to include fr in study.languages (with paq off, no paq_terms needed for fr)
    ini_path = env["priv"] / "config.ini"
    orig_ini = ini_path.read_text(encoding="utf-8")
    try:
        ini_path.write_text(re.sub(r'languages = "[^"]+"', 'languages = "de | en | it | fr"', orig_ini), encoding="utf-8")

        s, cfg = call(env, "config&module=custom_q")
        assert s == 200, cfg
        assert cfg["module_enabled"] is True
        assert set(cfg["languages"]) == {"en", "fr"}  # de skipped because incomplete!

        s, texts = call(env, "texts")
        assert s == 200
        assert "fr" in texts and texts["fr"]["custom_q_title"] == "Titre FR"
        assert "custom_q_title" not in texts.get("de", {})
    finally:
        ini_path.write_text(orig_ini, encoding="utf-8")


def assign_clips(env, mod_id: str, clip_ids: list[int]):
    with sqlite3.connect(env["db"]) as c:
        c.execute("DELETE FROM clip_use WHERE module_id = ?", (mod_id,))
        for cid in clip_ids:
            c.execute("INSERT INTO clip_use (clip_id, module_id) VALUES (?, ?)", (cid, mod_id))


def csrf_token(html: str) -> str:
    m = re.search(r'name="csrf" value="([^"]+)"', html)
    assert m, "csrf token not found"
    return m.group(1)


def install_test_survey(env, mod_id: str = "test_survey") -> str:
    src = env["priv"] / "modules" / "example_survey"
    dst = env["priv"] / "modules" / mod_id
    (dst / "texts").mkdir(parents=True, exist_ok=True)
    m = json.loads((src / "module.json").read_text(encoding="utf-8"))
    m["id"] = mod_id
    m["status"] = "ready"
    (dst / "module.json").write_text(json.dumps(m), encoding="utf-8")
    for tf in (src / "texts").glob("*.json"):
        tx = json.loads(tf.read_text(encoding="utf-8"))
        (dst / "texts" / tf.name).write_text(json.dumps({k.replace("example_survey_", f"{mod_id}_"): v for k, v in tx.items()}), encoding="utf-8")
    return mod_id


def test_no_recordings_allows_standalone_admin_activation_and_session(env):
    """Survey module with no associated recordings can be enabled in Admin and started as standalone via API."""
    install_test_survey(env)
    assign_clips(env, "test_survey", [])
    op = admin(env)
    with op.open(f"{env['url']}/admin.php?tab=modules") as r:
        tok = csrf_token(r.read().decode())
    post_data = urllib.parse.urlencode([
        ("csrf", tok), ("action", "save_modules"),
        ("modules[]", "test_survey"), ("order[test_survey]", "1"),
    ]).encode()
    with op.open(urllib.request.Request(f"{env['url']}/admin.php", data=post_data)) as r:
        body = r.read().decode()
    assert "Modules saved: test_survey" in body

    # Server-side POST session succeeds as a standalone questionnaire without clips
    s, sess = call(env, "session", "POST", {
        "module": "test_survey", "language": "en", "access_code": "TSTGCODE",
    })
    assert s == 200 and sess["volume_url"] is None
    s, nxt = call(env, f"next&pid={sess['participant_id']}")
    assert s == 200 and nxt["done"] is False and nxt["item"]["standalone"] is True


def test_test_survey_api_validation_persistence_and_csv_export(env):
    """Multiple recordings, playback enforcement, all 4 question types, per-clip storage, and CSV export."""
    install_test_survey(env)
    assign_clips(env, "test_survey", [1, 2])
    set_setting(env, "modules.enabled", ["test_survey"])

    s, cfg = call(env, "config&module=test_survey")
    assert s == 200, cfg
    assert cfg["module"] == "test_survey" and cfg["module_enabled"] is True
    assert [q["type"] for q in cfg["questions"]] == ["single", "multiple", "scale", "text"]

    # Playback enforcement on non-test group (OPENCODE)
    s, sess_enf = call(env, "session", "POST", {
        "module": "test_survey", "language": "en", "access_code": "OPENCODE",
    })
    assert s == 200 and sess_enf["volume_url"] is not None
    pid_enf = sess_enf["participant_id"]
    s, nxt = call(env, f"next&pid={pid_enf}")
    assert s == 200 and nxt["done"] is False
    pres_enf = nxt["item"]["presentation_id"]
    s, err = call(env, "response", "POST", {
        "participant_id": pid_enf, "presentation_id": pres_enf,
        "answers": {"visit_purpose": "walk", "noticed_sounds": ["birds"], "comfort": 4},
    })
    assert s == 400 and "played to the end" in err["detail"]

    # Test group (TSTGCODE) session with 2 recordings and demographics/ISO metadata
    s, sess = call(env, "session", "POST", {
        "module": "test_survey", "language": "en", "access_code": "TSTGCODE",
        "listening_device": "headphones", "listening_environment": "quiet",
        "age_group": "25-34", "gender": "na", "first_language": "en",
        "sound_expertise": "hobby", "residence": "city",
        "site_relation": "resident", "participant_type": "lay",
    })
    assert s == 200 and sess["volume_url"] is not None
    pid = sess["participant_id"]

    # Clip 1
    s, n1 = call(env, f"next&pid={pid}")
    assert s == 200 and not n1["done"] and n1["item"]["n_total"] == 2
    p1, c1 = n1["item"]["presentation_id"], n1["item"]["clip_id"]

    # Missing required answer -> 400
    s, _ = call(env, "response", "POST", {
        "participant_id": pid, "presentation_id": p1,
        "answers": {"visit_purpose": "walk"},
    })
    assert s == 400

    # Invalid option -> 400
    s, _ = call(env, "response", "POST", {
        "participant_id": pid, "presentation_id": p1,
        "answers": {"visit_purpose": "bogus", "noticed_sounds": ["birds"], "comfort": 4},
    })
    assert s == 400

    # Valid submission for clip 1 (with formula-injection payload in optional free text)
    s, res1 = call(env, "response", "POST", {
        "participant_id": pid, "presentation_id": p1,
        "answers": {
            "visit_purpose": "walk",
            "noticed_sounds": ["birds", "water"],
            "comfort": 5,
            "notes": "=cmd|'/C calc'!A0",
        },
    })
    assert s == 200 and res1["done"] is False

    # Duplicate submit for clip 1 -> 409
    s, _ = call(env, "response", "POST", {
        "participant_id": pid, "presentation_id": p1,
        "answers": {"visit_purpose": "walk", "noticed_sounds": ["birds"], "comfort": 5},
    })
    assert s == 409

    # Clip 2
    s, n2 = call(env, f"next&pid={pid}")
    assert s == 200 and not n2["done"] and n2["item"]["n_done"] == 1
    p2, c2 = n2["item"]["presentation_id"], n2["item"]["clip_id"]
    s, res2 = call(env, "response", "POST", {
        "participant_id": pid, "presentation_id": p2,
        "answers": {"visit_purpose": "rest", "noticed_sounds": ["music"], "comfort": 3},
    })
    assert s == 200 and res2["done"] is True

    # Wide CSV export + per-clip columns + formula safety (TSTGCODE is a test group: excluded unless include_test=1)
    op = admin(env)
    with op.open(f"{env['url']}/report.php?download=survey&module=test_survey") as r:
        assert r.status == 200
        no_test_rows = list(csv.DictReader(io.StringIO(r.read().decode("utf-8-sig"))))
    assert not any(x["participant_id"] == pid for x in no_test_rows)

    with op.open(f"{env['url']}/report.php?download=survey&module=test_survey&include_test=1") as r:
        assert r.status == 200
        rows = list(csv.DictReader(io.StringIO(r.read().decode("utf-8-sig"))))
    mine = [x for x in rows if x["participant_id"] == pid]
    assert len(mine) == 2
    assert mine[0]["order_index"] == "1" and mine[0]["clip_id"] == str(c1) and mine[0]["filename"] == f"clip_0{c1}.flac"
    assert mine[0]["visit_purpose"] == "walk" and mine[0]["noticed_sounds"] == "birds|water"
    assert mine[0]["notes"].startswith("'")
    assert mine[0]["age_group"] == "25-34" and mine[0]["site_relation"] == "resident"
    assert mine[0]["environment_source"] == "recorded" and mine[0]["environment_indoor"] == "unspecified"
    assert mine[1]["order_index"] == "2" and mine[1]["clip_id"] == str(c2) and mine[1]["visit_purpose"] == "rest"
    assert {c1, c2} == {1, 2}

    # Long CSV export includes clip_id and filename, and respects include_test=1
    with op.open(f"{env['url']}/report.php?download=survey_long") as r:
        assert r.status == 200
        no_test_long = list(csv.DictReader(io.StringIO(r.read().decode("utf-8-sig"))))
    assert not any(x["participant_id"] == pid for x in no_test_long)

    with op.open(f"{env['url']}/report.php?download=survey_long&include_test=1") as r:
        assert r.status == 200
        long_rows = list(csv.DictReader(io.StringIO(r.read().decode("utf-8-sig"))))
    assert any(x["participant_id"] == pid and x["clip_id"] == str(c2) and x["question_id"] == "comfort" and x["answer_text"] == "3" for x in long_rows)


def test_php80_compatibility_guard():
    """New survey PHP code avoids PHP 8.1+ syntax/functions (website runs PHP 8.0.30)."""
    for rel in ("private/lib/survey_api.php",):
        src = (ROOT / rel).read_text(encoding="utf-8")
        assert not re.search(r"\):\s*never\b", src), f"{rel} uses PHP 8.1 'never' return type"
        assert not re.search(r"\b(readonly\s+|enum\s+\w+|array_is_list\s*\()", src), f"{rel} uses PHP 8.1+ syntax"


def test_setup_mysql_survey_index_migration_order():
    """MySQL migration adds uq_survey_pres_answer before dropping uq_survey_answer, even if presentation_id already exists."""
    src = (ROOT / "private/setup.php").read_text(encoding="utf-8")
    add_pos = src.find("ADD UNIQUE KEY uq_survey_pres_answer")
    drop_pos = src.find("DROP INDEX uq_survey_answer")
    assert add_pos != -1 and drop_pos != -1
    assert add_pos < drop_pos, "uq_survey_pres_answer must be added before dropping FK-backing uq_survey_answer"
    has_pres_pos = src.find("!$hasSurveyPres")
    assert has_pres_pos != -1
    # Index migration block must not be gated inside if (!$hasSurveyPres)
    assert "INFORMATION_SCHEMA.STATISTICS" in src
    assert src.find("INFORMATION_SCHEMA.STATISTICS") > has_pres_pos


def _report_codes(op, env):
    html = op.open(f"{env['url']}/report.php").read().decode()
    m = re.search(r"const D = (\{.*?\});\n", html)
    assert m, "report.php did not embed D json"
    data = json.loads(m.group(1))
    return {c["code"].replace("-", ""): c for c in data["codes"]}


def _csrf(html):
    m = re.search(r'name="csrf" value="([^"]+)"', html)
    assert m
    return m.group(1)


def test_survey_group_counts_dedup_and_report_visibility(env):
    """Group counts include survey_sessions (started/finished), isolate groups, deduplicate mixed-module person_id, enforce max_uses, and cascade delete."""
    install_test_survey(env)
    with sqlite3.connect(env["db"]) as c:
        cid = c.execute("SELECT clip_id FROM clips ORDER BY clip_id LIMIT 1").fetchone()[0]
        c.execute("INSERT OR IGNORE INTO clip_use (clip_id, module_id) VALUES (?, 'test_survey')", (cid,))
        c.execute("INSERT OR IGNORE INTO clip_use (clip_id, module_id) VALUES (?, 'paq')", (cid,))
    set_setting(env, "modules.enabled", ["test_survey"])
    set_setting(env, "stimuli.clips_per_participant", 1)
    set_setting(env, "stimuli.require_full_play", False)

    op = admin(env)

    # Create two isolated groups: Group A (max 2) and Group B (unlimited)
    ghtml = op.open(f"{env['url']}/admin.php?tab=groups").read().decode()
    token = _csrf(ghtml)
    op.open(urllib.request.Request(f"{env['url']}/admin.php?tab=groups", data=urllib.parse.urlencode({
        "csrf": token, "action": "add_group", "name": "Survey Group A", "max": "2", "until": "",
    }).encode())).read()
    ghtml = op.open(f"{env['url']}/admin.php?tab=groups").read().decode()
    token = _csrf(ghtml)
    op.open(urllib.request.Request(f"{env['url']}/admin.php?tab=groups", data=urllib.parse.urlencode({
        "csrf": token, "action": "add_group", "name": "Survey Group B", "max": "0", "until": "",
    }).encode())).read()

    codes_before = _report_codes(op, env)
    code_a = next(k for k, v in codes_before.items() if v["group"] == "Survey Group A")
    code_b = next(k for k, v in codes_before.items() if v["group"] == "Survey Group B")
    assert codes_before[code_a]["started"] == 0 and codes_before[code_a]["finished"] == 0
    assert codes_before[code_b]["started"] == 0 and codes_before[code_b]["finished"] == 0

    ov_before = op.open(f"{env['url']}/admin.php?tab=overview").read().decode()
    m_ov = re.search(r"Survey sessions started: (\d+), finished: (\d+)", ov_before)
    assert m_ov, "Overview missing Survey sessions counts"
    ov_s0, ov_f0 = int(m_ov.group(1)), int(m_ov.group(2))

    # 1) Started (unfinished) survey session in Group A -> 1 started, 0 finished
    st, s1 = call(env, "session&module=test_survey", "POST", {"access_code": code_a, "language": "en"})
    assert st == 200
    codes = _report_codes(op, env)
    assert codes[code_a]["started"] == 1 and codes[code_a]["finished"] == 0
    assert codes[code_b]["started"] == 0 and codes[code_b]["finished"] == 0

    overview = op.open(f"{env['url']}/admin.php?tab=overview").read().decode()
    assert f"Survey sessions started: {ov_s0 + 1}, finished: {ov_f0}" in overview

    # 2) Finish that session in Group A -> 1 started, 1 finished
    st, nxt = call(env, f"next&module=test_survey&pid={s1['participant_id']}")
    assert st == 200
    pres1 = nxt["item"]["presentation_id"]
    assert call(env, "play&module=test_survey", "POST", {"participant_id": s1["participant_id"], "presentation_id": pres1, "event": "play"})[0] == 200
    assert call(env, "play&module=test_survey", "POST", {"participant_id": s1["participant_id"], "presentation_id": pres1, "event": "ended"})[0] == 200
    assert call(env, "response&module=test_survey", "POST", {
        "participant_id": s1["participant_id"], "presentation_id": pres1,
        "answers": {"visit_purpose": "rest", "noticed_sounds": ["birds"], "comfort": 4},
    })[0] == 200

    codes = _report_codes(op, env)
    assert codes[code_a]["started"] == 1 and codes[code_a]["finished"] == 1
    assert codes[code_b]["started"] == 0 and codes[code_b]["finished"] == 0

    # 3) Mixed-module run in Group A (PAQ finished -> survey unfinished -> survey finished) counts as 1 person (total 2), not 3
    set_setting(env, "modules.enabled", ["paq", "test_survey"])
    st, paq_s = call(env, "session", "POST", {"access_code": code_a, "language": "en"})
    assert st == 200
    st, paq_nxt = call(env, f"next&pid={paq_s['participant_id']}")
    assert st == 200
    paq_pres = paq_nxt["item"]["presentation_id"]
    assert call(env, "play", "POST", {"participant_id": paq_s["participant_id"], "presentation_id": paq_pres, "event": "play"})[0] == 200
    assert call(env, "play", "POST", {"participant_id": paq_s["participant_id"], "presentation_id": paq_pres, "event": "ended"})[0] == 200
    assert call(env, "response", "POST", {
        "participant_id": paq_s["participant_id"], "presentation_id": paq_pres,
        "ratings": {k: 3 for k in ("pleasant", "vibrant", "eventful", "chaotic", "annoying", "monotonous", "uneventful", "calm")}, "noticed_sounds": ["birds"], "comfort": 4,
    })[0] == 200

    # Start second module (survey) linked to PAQ session -> still 2 started, but only 1 finished (mixed-module person is unfinished)
    st, s2 = call(env, "session", "POST", {
        "module": "test_survey", "access_code": code_a, "language": "en", "person_id": paq_s["participant_id"],
    })
    assert st == 200
    codes = _report_codes(op, env)
    assert codes[code_a]["started"] == 2 and codes[code_a]["finished"] == 1
    assert codes[code_a]["status"] == "used_up"

    # max_uses=2 now blocks a 3rd person on Group A, while Group B remains unaffected
    st, blocked = call(env, "session", "POST", {"module": "test_survey", "access_code": code_a, "language": "en"})
    assert st == 403 and blocked["detail"] == "access_code_used_up"

    # Finish second module of mixed-module person -> 2 started, 2 finished
    st, nxt2 = call(env, f"next&pid={s2['participant_id']}")
    assert st == 200
    pres2 = nxt2["item"]["presentation_id"]
    assert call(env, "play", "POST", {"participant_id": s2["participant_id"], "presentation_id": pres2, "event": "play"})[0] == 200
    assert call(env, "play", "POST", {"participant_id": s2["participant_id"], "presentation_id": pres2, "event": "ended"})[0] == 200
    st_r2, res_r2 = call(env, "response", "POST", {
        "participant_id": s2["participant_id"], "presentation_id": pres2,
        "answers": {"visit_purpose": "walk", "noticed_sounds": ["traffic"], "comfort": 2},
    })
    assert st_r2 == 200, res_r2

    codes = _report_codes(op, env)
    assert codes[code_a]["started"] == 2 and codes[code_a]["finished"] == 2
    assert codes[code_b]["started"] == 0 and codes[code_b]["finished"] == 0

    # Group B session only affects Group B
    st, sb = call(env, "session", "POST", {"module": "test_survey", "access_code": code_b, "language": "en"})
    assert st == 200
    codes = _report_codes(op, env)
    assert codes[code_b]["started"] == 1 and codes[code_b]["finished"] == 0
    assert codes[code_a]["started"] == 2 and codes[code_a]["finished"] == 2

    # Report tab & CSV export visibility
    rep_tab = op.open(f"{env['url']}/admin.php?tab=report").read().decode()
    assert "report.php?download=survey&amp;module=test_survey" in rep_tab
    with op.open(f"{env['url']}/report.php?download=survey&module=test_survey") as r:
        assert r.status == 200
        rows = list(csv.DictReader(io.StringIO(r.read().decode("utf-8-sig"))))
    assert any(x["participant_id"] == s1["participant_id"] and x["group"] == "Survey Group A" for x in rows)
    assert any(x["participant_id"] == s2["participant_id"] and x["group"] == "Survey Group A" for x in rows)

    # Deleting Group A without confirmation is blocked; deleting with_sessions cascades to survey_* without touching Group B
    ghtml = op.open(f"{env['url']}/admin.php?tab=groups").read().decode()
    assert f"has 2 sessions: cannot be deleted" in ghtml
    token = _csrf(ghtml)
    res_block = op.open(urllib.request.Request(f"{env['url']}/admin.php?tab=groups", data=urllib.parse.urlencode({
        "csrf": token, "action": "delete_group", "code": code_a,
    }).encode())).read().decode()
    assert "Not done" in res_block

    ghtml = op.open(f"{env['url']}/admin.php?tab=groups").read().decode()
    token = _csrf(ghtml)
    res_del = op.open(urllib.request.Request(f"{env['url']}/admin.php?tab=groups", data=urllib.parse.urlencode({
        "csrf": token, "action": "delete_group", "code": code_a, "with_sessions": "1", "understood": "1",
    }).encode())).read().decode()
    assert "Group and its sessions deleted" in res_del
    with sqlite3.connect(env["db"]) as c:
        assert c.execute("SELECT COUNT(*) FROM survey_sessions WHERE access_code = ?", (code_a,)).fetchone()[0] == 0
        assert c.execute("SELECT COUNT(*) FROM survey_sessions WHERE access_code = ?", (code_b,)).fetchone()[0] == 1


def test_delete_group_rolls_back_on_survey_delete_failure(env):
    """Real SQL errors during survey_* deletion roll back the outer transaction and preserve group + sessions."""
    install_test_survey(env)
    with sqlite3.connect(env["db"]) as c:
        cid = c.execute("SELECT clip_id FROM clips ORDER BY clip_id LIMIT 1").fetchone()[0]
        c.execute("INSERT OR IGNORE INTO clip_use (clip_id, module_id) VALUES (?, 'test_survey')", (cid,))
        c.execute("INSERT OR IGNORE INTO clip_use (clip_id, module_id) VALUES (?, 'paq')", (cid,))
    set_setting(env, "modules.enabled", ["paq", "test_survey"])
    set_setting(env, "stimuli.clips_per_participant", 1)
    set_setting(env, "stimuli.require_full_play", False)

    op = admin(env)
    ghtml = op.open(f"{env['url']}/admin.php?tab=groups").read().decode()
    op.open(urllib.request.Request(f"{env['url']}/admin.php?tab=groups", data=urllib.parse.urlencode({
        "csrf": _csrf(ghtml), "action": "add_group", "name": "Rollback Group", "max": "0", "until": "",
    }).encode())).read()
    code_r = next(k for k, v in _report_codes(op, env).items() if v["group"] == "Rollback Group")

    # Create both PAQ and survey data in Rollback Group
    st, paq_s = call(env, "session", "POST", {"access_code": code_r, "language": "en"})
    assert st == 200
    st, s_s = call(env, "session", "POST", {"module": "test_survey", "access_code": code_r, "language": "en"})
    assert st == 200
    st, nxt = call(env, f"next&pid={s_s['participant_id']}")
    assert st == 200
    pres_id = nxt["item"]["presentation_id"]
    assert call(env, "play", "POST", {"participant_id": s_s["participant_id"], "presentation_id": pres_id, "event": "play"})[0] == 200
    assert call(env, "play", "POST", {"participant_id": s_s["participant_id"], "presentation_id": pres_id, "event": "ended"})[0] == 200
    assert call(env, "response", "POST", {
        "participant_id": s_s["participant_id"], "presentation_id": pres_id,
        "answers": {"visit_purpose": "rest", "noticed_sounds": ["birds"], "comfort": 4},
    })[0] == 200

    # Induce a real SQL failure on survey_answers deletion
    with sqlite3.connect(env["db"]) as c:
        c.execute("CREATE TRIGGER block_survey_answer_del BEFORE DELETE ON survey_answers BEGIN SELECT RAISE(ABORT, 'simulated delete failure'); END;")

    try:
        ghtml = op.open(f"{env['url']}/admin.php?tab=groups").read().decode()
        res = op.open(urllib.request.Request(f"{env['url']}/admin.php?tab=groups", data=urllib.parse.urlencode({
            "csrf": _csrf(ghtml), "action": "delete_group", "code": code_r, "with_sessions": "1", "understood": "1",
        }).encode())).read().decode()
        assert "Not done" in res and "simulated delete failure" in res

        # Group code and ALL PAQ + survey rows must remain intact (no partial deletion)
        assert code_r in _report_codes(op, env)
        with sqlite3.connect(env["db"]) as c:
            assert c.execute("SELECT COUNT(*) FROM participants WHERE access_code = ?", (code_r,)).fetchone()[0] == 1
            assert c.execute("SELECT COUNT(*) FROM survey_sessions WHERE access_code = ?", (code_r,)).fetchone()[0] == 1
            assert c.execute("SELECT COUNT(*) FROM survey_answers WHERE participant_id = ?", (s_s["participant_id"],)).fetchone()[0] == 4
    finally:
        with sqlite3.connect(env["db"]) as c:
            c.execute("DROP TRIGGER IF EXISTS block_survey_answer_del")

    # Once the trigger is removed, deletion succeeds cleanly
    ghtml = op.open(f"{env['url']}/admin.php?tab=groups").read().decode()
    res_ok = op.open(urllib.request.Request(f"{env['url']}/admin.php?tab=groups", data=urllib.parse.urlencode({
        "csrf": _csrf(ghtml), "action": "delete_group", "code": code_r, "with_sessions": "1", "understood": "1",
    }).encode())).read().decode()
    assert "Group and its sessions deleted" in res_ok
    assert code_r not in _report_codes(op, env)


def test_delete_group_succeeds_when_survey_tables_missing(tmp_path):
    """paq_delete_access_code skips missing survey_* tables cleanly on pre-survey DBs."""
    priv = tmp_path / "private"
    priv.mkdir()
    db_file = tmp_path / "study.sqlite"
    codes_file = priv / "access_codes.csv"
    codes_file.write_text("code,max_uses,valid_until,note,test\nOLDGROUP,0,,Legacy,0\n", encoding="utf-8")
    with sqlite3.connect(db_file) as c:
        c.executescript(
            "CREATE TABLE participants (participant_id TEXT PRIMARY KEY, access_code TEXT, person_id TEXT, finished_at TEXT);"
            "CREATE TABLE presentations (presentation_id INTEGER PRIMARY KEY, participant_id TEXT, repeat_of INTEGER);"
            "CREATE TABLE play_events (event_id INTEGER PRIMARY KEY, presentation_id INTEGER);"
            "CREATE TABLE interview_steps (step_id INTEGER PRIMARY KEY, presentation_id INTEGER);"
            "CREATE TABLE scale_answers (answer_id INTEGER PRIMARY KEY, presentation_id INTEGER);"
            "CREATE TABLE ratings (rating_id INTEGER PRIMARY KEY, presentation_id INTEGER);"
            "CREATE TABLE rgt_participants (participant_id TEXT PRIMARY KEY, access_code TEXT, person_id TEXT, finished_at TEXT);"
            "CREATE TABLE rgt_triads (triad_id INTEGER PRIMARY KEY, participant_id TEXT);"
            "CREATE TABLE rgt_constructs (construct_id INTEGER PRIMARY KEY, participant_id TEXT, nearest_construct INTEGER);"
            "CREATE TABLE rgt_play_events (event_id INTEGER PRIMARY KEY, triad_id INTEGER);"
            "CREATE TABLE rgt_responses (response_id INTEGER PRIMARY KEY, triad_id INTEGER);"
            "CREATE TABLE rgt_judgements (judgement_id INTEGER PRIMARY KEY, construct_id INTEGER);"
            "INSERT INTO participants VALUES ('P1', 'OLDGROUP', 'P1', NULL);"
        )
    php = (
        f"require '{ROOT}/private/lib/config.php';"
        f"require '{ROOT}/private/lib/core.php';"
        f"$cfg = ['_private_dir' => '{priv}', 'access' => ['codes_file' => 'access_codes.csv']];"
        f"$pdo = new PDO('sqlite:{db_file}');"
        f"$pdo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);"
        f"paq_delete_access_code($cfg, $pdo, 'OLDGROUP', true);"
    )
    r = subprocess.run(["php", "-r", php], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    with sqlite3.connect(db_file) as c:
        assert c.execute("SELECT COUNT(*) FROM participants").fetchone()[0] == 0
    assert "OLDGROUP" not in codes_file.read_text(encoding="utf-8")


def test_report_test_group_filter_groups_list_and_csv_consistency(env):
    """Report Groups list, test-group filter, and all PAQ + survey CSVs are consistent and never leak test data when filter is off."""
    install_test_survey(env)
    with sqlite3.connect(env["db"]) as c:
        cid = c.execute("SELECT clip_id FROM clips ORDER BY clip_id LIMIT 1").fetchone()[0]
        c.execute("INSERT OR IGNORE INTO clip_use (clip_id, module_id) VALUES (?, 'test_survey')", (cid,))
        c.execute("INSERT OR IGNORE INTO clip_use (clip_id, module_id) VALUES (?, 'paq')", (cid,))
    set_setting(env, "modules.enabled", ["paq", "test_survey"])
    set_setting(env, "stimuli.clips_per_participant", 1)
    set_setting(env, "stimuli.require_full_play", False)

    op = admin(env)
    ghtml = op.open(f"{env['url']}/admin.php?tab=groups").read().decode()
    op.open(urllib.request.Request(f"{env['url']}/admin.php?tab=groups", data=urllib.parse.urlencode({
        "csrf": _csrf(ghtml), "action": "add_group", "name": "Survey Normal", "max": "0", "until": "",
    }).encode())).read()
    ghtml = op.open(f"{env['url']}/admin.php?tab=groups").read().decode()
    op.open(urllib.request.Request(f"{env['url']}/admin.php?tab=groups", data=urllib.parse.urlencode({
        "csrf": _csrf(ghtml), "action": "add_group", "name": "Survey Test", "max": "0", "until": "", "test": "1",
    }).encode())).read()
    codes_map = _report_codes(op, env)
    code_norm = next(k for k, v in codes_map.items() if v["group"] == "Survey Normal")
    code_test = next(k for k, v in codes_map.items() if v["group"] == "Survey Test")

    # Normal group: survey-only completed session (no PAQ session!)
    st, sn = call(env, "session", "POST", {"module": "test_survey", "access_code": code_norm, "language": "en"})
    assert st == 200
    pn = call(env, f"next&pid={sn['participant_id']}")[1]["item"]["presentation_id"]
    assert call(env, "play", "POST", {"participant_id": sn["participant_id"], "presentation_id": pn, "event": "play"})[0] == 200
    assert call(env, "play", "POST", {"participant_id": sn["participant_id"], "presentation_id": pn, "event": "ended"})[0] == 200
    assert call(env, "response", "POST", {
        "participant_id": sn["participant_id"], "presentation_id": pn,
        "answers": {"visit_purpose": "rest", "noticed_sounds": ["birds"], "comfort": 4},
    })[0] == 200

    # Test group: mixed PAQ + survey completed session
    st, tp = call(env, "session", "POST", {"module": "paq", "access_code": code_test, "language": "en"})
    assert st == 200
    pp = call(env, f"next&pid={tp['participant_id']}")[1]["item"]["presentation_id"]
    assert call(env, "response", "POST", {
        "participant_id": tp["participant_id"], "presentation_id": pp,
        "ratings": {k: 3 for k in ("pleasant", "vibrant", "eventful", "chaotic", "annoying", "monotonous", "uneventful", "calm")}, "noticed_sounds": ["birds"], "comfort": 4,
    })[0] == 200
    st, ts = call(env, "session", "POST", {"module": "test_survey", "access_code": code_test, "language": "en", "person_id": tp["participant_id"]})
    assert st == 200
    pt = call(env, f"next&pid={ts['participant_id']}")[1]["item"]["presentation_id"]
    assert call(env, "response", "POST", {
        "participant_id": ts["participant_id"], "presentation_id": pt,
        "answers": {"visit_purpose": "walk", "noticed_sounds": ["traffic"], "comfort": 2, "notes": "<script>alert(1)</script> test note"},
    })[0] == 200

    def rep_json(qs=""):
        html = op.open(f"{env['url']}/report.php{qs}").read().decode()
        return json.loads(re.search(r"const D = (\{.*?\});\n", html).group(1))

    # Filter OFF: Groups list and D.surveys exclude Survey Test (no test data leaked in __DATA__)
    d_off = rep_json()
    assert "Survey Normal" in d_off["all_groups"] and "Survey Test" not in d_off["all_groups"]
    assert any(m["id"] == "test_survey" for m in d_off["survey_modules"])
    sv_off = next(s for s in d_off["surveys"] if s["id"] == "test_survey")
    assert sv_off["included"] >= 1 and sv_off["responses"] >= 1
    notes_off = next(q for q in sv_off["questions"] if q["id"] == "notes")
    assert not any("test note" in x["text"] for x in notes_off["samples"])

    d_norm_only = rep_json("?gsel=1&g[]=Survey%20Normal")
    sv_norm = next(s for s in d_norm_only["surveys"] if s["id"] == "test_survey")
    assert (sv_norm["started"], sv_norm["finished"], sv_norm["included"], sv_norm["responses"]) == (1, 1, 1, 1)

    for dl in ("ratings", "participants", "survey&module=test_survey", "survey_long"):
        rows = list(csv.DictReader(io.StringIO(op.open(f"{env['url']}/report.php?download={dl}").read().decode("utf-8-sig"))))
        groups_seen = {r["group"] for r in rows}
        assert "Survey Test" not in groups_seen, f"{dl} leaked test group when filter is off"
        if dl.startswith("survey"):
            assert "Survey Normal" in groups_seen

    # Filter ON (include_test=1): Groups list, D.surveys, and all CSVs include Survey Test
    d_on = rep_json("?include_test=1")
    assert "Survey Normal" in d_on["all_groups"] and "Survey Test" in d_on["all_groups"]
    d_both = rep_json("?include_test=1&gsel=1&g[]=Survey%20Normal&g[]=Survey%20Test")
    sv_on = next(s for s in d_both["surveys"] if s["id"] == "test_survey")
    assert (sv_on["started"], sv_on["finished"], sv_on["included"], sv_on["responses"]) == (2, 2, 2, 2)
    notes_on = next(q for q in sv_on["questions"] if q["id"] == "notes")
    assert notes_on["n"] == 1 and any("test note" in x["text"] for x in notes_on["samples"])

    # Selecting only Survey Test shows its survey overview without mixing into PAQ ratings count
    d_test_only = rep_json("?include_test=1&gsel=1&g[]=Survey%20Test")
    sv_test = next(s for s in d_test_only["surveys"] if s["id"] == "test_survey")
    assert (sv_test["started"], sv_test["finished"], sv_test["included"], sv_test["responses"]) == (1, 1, 1, 1)
    assert d_test_only["kpi"]["ratings"] == 1  # only the 1 PAQ rating from the mixed-module test session

    # Legacy pre-presentation_id survey rows (presentation_id/clip_id NULL) are still surfaced in overview & CSV
    with sqlite3.connect(env["db"]) as c:
        c.execute(
            "INSERT INTO survey_sessions (participant_id, module_id, person_id, access_code, language, started_at, finished_at, stop_reason, config_version) "
            "VALUES ('LEGACY-S1', 'example_survey', 'LEGACY-S1', ?, 'en', '2026-01-01T00:00:00Z', '2026-01-01T00:01:00Z', 'completed', '1.0')",
            (code_norm.lower(),),
        )
        c.execute(
            "INSERT INTO survey_answers (participant_id, module_id, presentation_id, clip_id, question_id, answer_text, submitted_at) "
            "VALUES ('LEGACY-S1', 'example_survey', NULL, NULL, 'visit_purpose', 'commute', '2026-01-01T00:01:00Z')"
        )
    d_leg = rep_json("?gsel=1&g[]=Survey%20Normal")
    sv_leg = next(s for s in d_leg["surveys"] if s["id"] == "example_survey")
    assert (sv_leg["started"], sv_leg["finished"], sv_leg["included"], sv_leg["responses"]) == (1, 1, 1, 1)
    leg_csv = list(csv.DictReader(io.StringIO(op.open(f"{env['url']}/report.php?download=survey&module=example_survey").read().decode("utf-8-sig"))))
    assert any(r["participant_id"] == "LEGACY-S1" and r["group"] == "Survey Normal" and r["visit_purpose"] == "commute" for r in leg_csv)

    for dl in ("ratings", "participants", "survey&module=test_survey", "survey_long"):
        rows = list(csv.DictReader(io.StringIO(op.open(f"{env['url']}/report.php?download={dl}&include_test=1").read().decode("utf-8-sig"))))
        groups_seen = {r["group"] for r in rows}
        assert "Survey Test" in groups_seen, f"{dl}&include_test=1 missing Survey Test"
        if dl.startswith("survey"):
            assert "Survey Normal" in groups_seen

    # Group selection filter (gsel=1&g[]=Survey Normal) excludes Survey Test even with include_test=1
    rows_g = list(csv.DictReader(io.StringIO(
        op.open(f"{env['url']}/report.php?download=survey&module=example_survey&include_test=1&gsel=1&g[]=Survey%20Normal").read().decode("utf-8-sig")
    )))
    assert {r["group"] for r in rows_g} == {"Survey Normal"}




