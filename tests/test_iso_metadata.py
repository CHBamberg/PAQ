"""Tests for the ISO/TS 12913-2 source-of-judgment metadata (environment source, indoor/outdoor, study type)."""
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

TESTGRP = "TSTG-CODE"
ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "secret-pw"
KEYS = ["study.environment_source", "study.environment_indoor", "study.study_type"]


def call(env, route, method="GET", body=None, **query):
    q = urllib.parse.urlencode({"r": route, **query})
    req = urllib.request.Request(f"{env['url']}/api.php?{q}", method=method, headers={"Content-Type": "application/json"},
                                 data=json.dumps(body).encode() if body is not None else None)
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


def set_setting(env, key, value):
    """A study-wide setting as the admin area stores it (JSON in the settings table)."""
    sql(env, "DELETE FROM settings WHERE skey = ?", key)
    sql(env, "INSERT INTO settings (skey, svalue, updated_at) VALUES (?, ?, 'x')", key, json.dumps(value))


def reset_settings(env):
    for k in KEYS:
        sql(env, "DELETE FROM settings WHERE skey = ?", k)
    sql(env, "DELETE FROM group_settings WHERE skey IN (?, ?, ?)", *KEYS)


@pytest.fixture(autouse=True)
def clean(env):
    reset_settings(env)
    yield
    reset_settings(env)


def start(env, body_extra=None):
    body = {"language": "en", "access_code": TESTGRP, "module": "paq", "listening_device": "headphones",
            "listening_environment": "quiet", "age_group": "25-34", "gender": "na", "first_language": "en",
            "sound_expertise": "hobby", "residence": "city", **(body_extra or {})}
    s, r = call(env, "session", "POST", body)
    assert s == 200, r
    return r["participant_id"]


def stored(env, pid):
    return sql(env, "SELECT environment_source, environment_indoor, study_type FROM participants WHERE participant_id = ?", pid)[0]


# ------------------------------------------------------------------ schema and manifest

def test_columns_exist(env):
    """The three columns exist on participants with the expected types."""
    cols = {r[1]: (r[2], r[3], r[4]) for r in sql(env, "PRAGMA table_info(participants)")}
    assert cols["environment_source"][0] == "TEXT" and cols["environment_source"][1] == 1
    assert cols["environment_indoor"][0] == "INTEGER" and cols["environment_indoor"][1] == 0
    assert cols["study_type"][0] == "TEXT" and cols["study_type"][1] == 1


def test_manifest_declares_the_settings():
    """core/module.json declares the three settings with their allowed values."""
    mod = json.loads((ROOT / "private/modules/core/module.json").read_text(encoding="utf-8"))
    by_key = {s["key"]: s for s in mod["settings"]}
    assert by_key["study.environment_source"]["options"] == ["real", "recorded", "virtual"]
    assert by_key["study.environment_indoor"]["options"] == ["unspecified", "indoor", "outdoor"]
    assert by_key["study.study_type"]["options"] == ["field", "laboratory"]
    assert all(by_key[k]["type"] == "enum" for k in KEYS)


def test_setup_migration_adds_missing_columns(env):
    """An installation from before this change: setup.php adds the columns back; running it again changes nothing."""
    pid = start(env)                                             # a session with the current columns
    for col in ["environment_source", "environment_indoor", "study_type"]:
        sql(env, f"ALTER TABLE participants DROP COLUMN {col}")  # the old table layout
    run = lambda: subprocess.run(["php", str(env["priv"] / "setup.php"), "--public-dir", str(env["priv"].parent / "public")],
                                 capture_output=True, text=True)
    first = run()
    assert first.returncode == 0, first.stdout + first.stderr
    assert first.stdout.count("ISO/TS 12913-2") == 3
    cols = {r[1] for r in sql(env, "PRAGMA table_info(participants)")}
    assert {"environment_source", "environment_indoor", "study_type"} <= cols
    assert stored(env, pid) == ("recorded", None, "laboratory")  # old sessions get the defaults
    second = run()
    assert second.returncode == 0, second.stdout + second.stderr
    assert "ISO/TS 12913-2" not in second.stdout


# ------------------------------------------------------------------ values stored on the session

def test_defaults_are_stored(env):
    """Without any setting: recorded, unspecified (NULL) and laboratory."""
    pid = start(env)
    assert stored(env, pid) == ("recorded", None, "laboratory")


def test_configured_values_are_stored(env):
    """Study-wide settings from the admin area are stored with every new session."""
    set_setting(env, "study.environment_source", "virtual")
    set_setting(env, "study.environment_indoor", "outdoor")
    set_setting(env, "study.study_type", "field")
    assert stored(env, start(env)) == ("virtual", 0, "field")


@pytest.mark.parametrize("value, db_value", [("indoor", 1), ("outdoor", 0), ("unspecified", None)])
def test_indoor_outdoor_mapping(env, value, db_value):
    """indoor is stored as 1, outdoor as 0, unspecified as NULL."""
    set_setting(env, "study.environment_indoor", value)
    assert stored(env, start(env))[1] == db_value


@pytest.mark.parametrize("key, bad, column, default", [
    ("study.environment_source", "photo", 0, "recorded"),
    ("study.environment_indoor", "inside", 1, None),
    ("study.study_type", "online", 2, "laboratory"),
])
def test_invalid_values_fall_back_to_defaults(env, key, bad, column, default):
    """A value outside the allowed list is not stored; the default is used instead (the session still starts)."""
    set_setting(env, key, bad)
    assert stored(env, start(env))[column] == default


def test_participant_cannot_set_them(env):
    """Values sent by the participant's browser are ignored."""
    set_setting(env, "study.study_type", "laboratory")
    pid = start(env, {"environment_source": "virtual", "environment_indoor": "outdoor", "study_type": "field"})
    assert stored(env, pid) == ("recorded", None, "laboratory")


def test_group_setting_overrides_study_setting(env):
    """A per-group value (admin area, group settings) applies to sessions of that group only."""
    set_setting(env, "study.study_type", "laboratory")
    sql(env, "INSERT INTO group_settings (skey, svalue, updated_at, gcode) VALUES ('study.study_type', '\"field\"', 'x', 'TSTGCODE')")
    assert stored(env, start(env))[2] == "field"
    # a session of another group (OPENCODE, no group settings) keeps the study-wide value
    assert stored(env, start(env, {"access_code": "OPENCODE"}))[2] == "laboratory"


def test_php_reader_falls_back():
    """paq_iso_metadata() returns the defaults for missing or invalid values (checked in PHP directly)."""
    php = (f"require {json.dumps(str(ROOT / 'private/lib/config.php'))}; "
           "echo json_encode(paq_iso_metadata(['study' => ['environment_source' => 'bogus', 'environment_indoor' => 'indoor', 'study_type' => null]]));")
    out = subprocess.run(["php", "-r", php], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == {"environment_source": "recorded", "environment_indoor": "indoor", "study_type": "laboratory"}


# ------------------------------------------------------------------ export and report

def admin(env):
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    op.open(urllib.request.Request(env["url"] + "/admin.php", data=urllib.parse.urlencode({"password": PASSWORD}).encode()))
    return op


def test_participants_csv_has_the_columns(env):
    """participants.csv contains the three columns, with indoor/outdoor written as words."""
    set_setting(env, "study.environment_source", "real")
    set_setting(env, "study.environment_indoor", "indoor")
    set_setting(env, "study.study_type", "field")
    pid = start(env)
    op = admin(env)
    with op.open(f"{env['url']}/report.php?download=participants&include_test=1&include_unfinished=1") as r:
        assert r.status == 200
        body = r.read().decode("utf-8-sig")                      # the export starts with a byte order mark
    rows = list(csv.DictReader(io.StringIO(body)))
    assert {"environment_source", "environment_indoor", "study_type"} <= set(rows[0].keys())
    mine = next(r for r in rows if r["participant_id"] == pid)
    assert (mine["environment_source"], mine["environment_indoor"], mine["study_type"]) == ("real", "indoor", "field")


def test_report_page_shows_the_metadata(env):
    """The analysis page carries the metadata counts (demographics panels)."""
    start(env)
    op = admin(env)
    with op.open(f"{env['url']}/report.php?include_test=1&include_unfinished=1") as r:
        page = r.read().decode()
    assert '"environment_source"' in page and '"study_type"' in page and '"environment_indoor"' in page
    assert re.search(r'"study_type":\{"[a-z]+":\d+', page)
