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
        ini_path.write_text(orig_ini.replace('languages = "de | en"', 'languages = "de | en | fr"'), encoding="utf-8")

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


def test_no_recordings_blocks_admin_activation_and_session(env):
    """Survey module with no associated recordings cannot be enabled in Admin/Group or started via API."""
    assign_clips(env, "example_survey", [])
    op = admin(env)
    with op.open(f"{env['url']}/admin.php?tab=modules") as r:
        tok = csrf_token(r.read().decode())
    post_data = urllib.parse.urlencode([
        ("csrf", tok), ("action", "save_modules"),
        ("modules[]", "example_survey"), ("order[example_survey]", "1"),
    ]).encode()
    with op.open(urllib.request.Request(f"{env['url']}/admin.php", data=post_data)) as r:
        body = r.read().decode()
    assert "no recordings associated" in body

    # Even if forced into settings, server-side POST session refuses without clips
    set_setting(env, "modules.enabled", ["example_survey"])
    s, err = call(env, "session", "POST", {
        "module": "example_survey", "language": "en", "access_code": "TSTGCODE",
    })
    assert s == 503 and err["detail"] == "no_clips"


def test_example_survey_api_validation_persistence_and_csv_export(env):
    """Multiple recordings, playback enforcement, all 4 question types, per-clip storage, and CSV export."""
    assign_clips(env, "example_survey", [1, 2])
    set_setting(env, "modules.enabled", ["example_survey"])

    s, cfg = call(env, "config&module=example_survey")
    assert s == 200, cfg
    assert cfg["module"] == "example_survey" and cfg["module_enabled"] is True
    assert [q["type"] for q in cfg["questions"]] == ["single", "multiple", "scale", "text"]

    # Playback enforcement on non-test group (OPENCODE)
    s, sess_enf = call(env, "session", "POST", {
        "module": "example_survey", "language": "en", "access_code": "OPENCODE",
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
        "module": "example_survey", "language": "en", "access_code": "TSTGCODE",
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

    # Wide CSV export + per-clip columns + formula safety
    op = admin(env)
    with op.open(f"{env['url']}/report.php?download=survey&module=example_survey") as r:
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

    # Long CSV export includes clip_id and filename
    with op.open(f"{env['url']}/report.php?download=survey_long") as r:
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

