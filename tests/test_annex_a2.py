"""Tests for the ISO/TS 12913-2 Annex A.2 participant classification (resident or visitor, lay or expert).

    pytest tests/test_annex_a2.py

The two answers are optional demographics. They are stored on the session (participants.site_relation and
participants.participant_type), only the listed values are kept, and they are exported to participants.csv.
"""
from __future__ import annotations

import csv
import http.cookiejar
import io
import json
import shutil
import sqlite3
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TESTGRP = "TSTG-CODE"
PASSWORD = "secret-pw"
COLS = ["site_relation", "participant_type"]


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


def start(env, body_extra=None):
    body = {"language": "en", "access_code": TESTGRP, "module": "paq", "listening_device": "headphones",
            "listening_environment": "quiet", "age_group": "25-34", "gender": "na", "first_language": "en",
            "sound_expertise": "hobby", "residence": "city", **(body_extra or {})}
    s, r = call(env, "session", "POST", body)
    assert s == 200, r
    return r["participant_id"]


def stored(env, pid):
    return sql(env, "SELECT site_relation, participant_type FROM participants WHERE participant_id = ?", pid)[0]


# ------------------------------------------------------------------ schema

def test_columns_exist(env):
    """Both columns exist on participants and are nullable (an unanswered question is NULL)."""
    cols = {r[1]: (r[2], r[3]) for r in sql(env, "PRAGMA table_info(participants)")}
    for c in COLS:
        assert c in cols, f"missing column {c}"
        assert cols[c][1] == 0, f"{c} must be nullable"


def test_schema_files_declare_the_columns():
    """Both schema files (SQLite and MySQL) declare the two columns on participants."""
    root = ROOT / "private"
    for name in ["schema.sqlite.sql", "schema.mysql.sql"]:
        text = (root / name).read_text(encoding="utf-8")
        table = text[text.index("CREATE TABLE IF NOT EXISTS participants"):]
        table = table[:table.index(") ENGINE") if ") ENGINE" in table else table.index(");")]
        for c in COLS:
            assert c in table, f"{name}: {c} missing from participants"


def test_setup_migration_adds_missing_columns(env):
    """An installation from before this change: setup.php adds the columns; running it again changes nothing."""
    pid = start(env, {"site_relation": "visitor", "participant_type": "expert"})
    for col in COLS:
        sql(env, f"ALTER TABLE participants DROP COLUMN {col}")
    run = lambda: subprocess.run(["php", str(env["priv"] / "setup.php"), "--public-dir", str(env["priv"].parent / "public")],
                                 capture_output=True, text=True)
    first = run()
    assert first.returncode == 0, first.stdout + first.stderr
    assert first.stdout.count("ISO/TS 12913-2 Annex A.2") == 2
    cols = {r[1] for r in sql(env, "PRAGMA table_info(participants)")}
    assert set(COLS) <= cols
    assert stored(env, pid) == (None, None)            # old sessions have no answer
    second = run()
    assert second.returncode == 0, second.stdout + second.stderr
    assert "Annex A.2" not in second.stdout


# ------------------------------------------------------------------ values

@pytest.mark.parametrize("site, typ", [("resident", "lay"), ("visitor", "expert"), ("na", "na")])
def test_valid_values_are_stored(env, site, typ):
    """Every allowed value is stored as sent."""
    pid = start(env, {"site_relation": site, "participant_type": typ})
    assert stored(env, pid) == (site, typ)


@pytest.mark.parametrize("bad", ["local", "RESIDENT", "", 0, True, ["visitor"], "visitor; DROP TABLE participants"])
def test_invalid_site_relation_is_null(env, bad):
    """Anything outside resident | visitor | na is stored as NULL; the session still starts."""
    pid = start(env, {"site_relation": bad, "participant_type": "lay"})
    assert stored(env, pid) == (None, "lay")


@pytest.mark.parametrize("bad", ["student", "EXPERT", "", None, 1])
def test_invalid_participant_type_is_null(env, bad):
    """Anything outside lay | expert | na is stored as NULL."""
    pid = start(env, {"site_relation": "resident", "participant_type": bad})
    assert stored(env, pid) == ("resident", None)


def test_missing_values_are_null(env):
    """Sessions that do not send the two answers (older clients, API calls) store NULL."""
    pid = start(env)
    assert stored(env, pid) == (None, None)


def test_other_demographics_unchanged(env):
    """The existing demographics are still stored in their columns next to the new ones."""
    pid = start(env, {"site_relation": "resident", "participant_type": "lay"})
    row = sql(env, "SELECT age_group, gender, first_language, sound_expertise, residence, environment_source "
                   "FROM participants WHERE participant_id = ?", pid)[0]
    assert row == ("25-34", "na", "en", "hobby", "city", "recorded")


# ------------------------------------------------------------------ export

def admin(env):
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    op.open(urllib.request.Request(env["url"] + "/admin.php", data=urllib.parse.urlencode({"password": PASSWORD}).encode()))
    return op


def test_participants_csv_has_the_columns(env):
    """participants.csv has both columns; the values of a session are written as sent, NULL as an empty cell."""
    answered = start(env, {"site_relation": "visitor", "participant_type": "expert"})
    unanswered = start(env)
    op = admin(env)
    with op.open(f"{env['url']}/report.php?download=participants&include_test=1&include_unfinished=1") as r:
        assert r.status == 200
        body = r.read().decode("utf-8-sig")                 # the export starts with a byte order mark
    rows = list(csv.DictReader(io.StringIO(body)))
    assert set(COLS) <= set(rows[0].keys())
    mine = next(r for r in rows if r["participant_id"] == answered)
    assert (mine["site_relation"], mine["participant_type"]) == ("visitor", "expert")
    none = next(r for r in rows if r["participant_id"] == unanswered)
    assert (none["site_relation"], none["participant_type"]) == ("", "")


def test_required_setting_defaults_to_true_and_is_listed(tmp_path):
    """interface.annex_a2_required is true when config.ini has no line for it, and module.json lists it as a bool
    in the Interface group. (The browser test checks that the browser receives it.)"""
    if shutil.which("php") is None:
        pytest.skip("the php command is not installed")
    ini = [line for line in (ROOT / "private" / "config.ini").read_text(encoding="utf-8").splitlines()
           if not line.startswith("annex_a2_required")]
    (tmp_path / "config.ini").write_text("\n".join(ini) + "\n", encoding="utf-8")
    script = "require $argv[1] . '/lib/config.php'; $c = paq_load_config($argv[2], false); echo json_encode($c['interface']['annex_a2_required']);"
    run = subprocess.run(["php", "-r", script, str(ROOT / "private"), str(tmp_path)], capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.stdout.strip() == "true"
    module = json.loads((ROOT / "private" / "modules" / "core" / "module.json").read_text(encoding="utf-8"))
    setting = next(s for s in module["settings"] if s["key"] == "interface.annex_a2_required")
    assert setting["type"] == "bool" and setting["group"] == "Interface"


def test_report_page_counts_the_answers(env):
    """The analysis page carries the counts of both items (demographics panels, missing answers counted as (missing))."""
    start(env, {"site_relation": "resident", "participant_type": "lay"})
    start(env)
    op = admin(env)
    with op.open(f"{env['url']}/report.php?include_test=1&include_unfinished=1") as r:
        page = r.read().decode()
    assert '"site_relation":{' in page and '"participant_type":{' in page
    assert '"(missing)"' in page
