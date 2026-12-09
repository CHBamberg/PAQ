"""Tests for the direct circumplex (x/y) PAQ response format."""
from __future__ import annotations

import csv
import http.cookiejar
import io
import json
import sqlite3
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "secret-pw"
PAQ_KEYS = ["pleasant", "vibrant", "eventful", "chaotic", "annoying", "monotonous", "uneventful", "calm"]


def call(env, route, method="GET", body=None):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(f"{env['url']}/api.php?r={route}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())


def sql(env, q, *a):
    with sqlite3.connect(env["db"]) as c:
        return c.execute(q, a).fetchall()


def set_setting(env, key, value):
    with sqlite3.connect(env["db"]) as c:
        c.execute("DELETE FROM settings WHERE skey = ?", (key,))
        c.execute("INSERT INTO settings (skey, svalue, updated_at) VALUES (?,?,?)", (key, json.dumps(value), "2026-01-01T00:00:00Z"))


def admin(env):
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    op.open(urllib.request.Request(env["url"] + "/admin.php", data=urllib.parse.urlencode({"password": PASSWORD}).encode()))
    return op


def start_session(env, code="TSTGCODE"):
    s, r = call(env, "session", "POST", {
        "language": "en", "access_code": code,
        "listening_device": "headphones", "listening_environment": "quiet",
        "age_group": "25-34", "gender": "na", "first_language": "en",
        "sound_expertise": "hobby", "residence": "city",
    })
    assert s == 200
    pid = r["participant_id"]
    s, nr = call(env, f"next&pid={pid}")
    assert s == 200 and not nr["done"]
    return pid, nr["item"]["presentation_id"]


def test_setting_default_and_invalid_fallback():
    """paq.response_format defaults to 'items' and invalid values fall back to 'items'."""
    php = (f"require {json.dumps(str(ROOT / 'private/lib/config.php'))}; "
           "echo json_encode([paq_response_format([]), paq_response_format(['paq' => ['response_format' => 'circumplex']]), paq_response_format(['paq' => ['response_format' => 'bogus']])]);")
    out = subprocess.run(["php", "-r", php], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == ["items", "circumplex", "items"]


def test_manifest_and_group_keys():
    """paq/module.json declares paq.response_format and PAQ_GROUP_KEYS includes it."""
    manifest = json.loads((ROOT / "private/modules/paq/module.json").read_text(encoding="utf-8"))
    by_key = {s["key"]: s for s in manifest["settings"]}
    assert by_key["paq.response_format"]["options"] == ["items", "circumplex"]
    php = f"require {json.dumps(str(ROOT / 'private/lib/config.php'))}; echo json_encode(PAQ_GROUP_KEYS);"
    out = subprocess.run(["php", "-r", php], capture_output=True, text=True, check=True).stdout
    assert "paq.response_format" in json.loads(out)


def test_setup_migration_relaxes_not_null_and_is_idempotent(env):
    """setup.php adds response_format/iso_pleasant/iso_eventful and relaxes NOT NULL on old ratings table."""
    with sqlite3.connect(env["db"]) as c:
        c.execute("DROP TABLE ratings")
        c.execute("""CREATE TABLE ratings (
            rating_id INTEGER PRIMARY KEY AUTOINCREMENT,
            presentation_id INTEGER NOT NULL UNIQUE REFERENCES presentations(presentation_id),
            pleasant INTEGER NOT NULL, vibrant INTEGER NOT NULL, eventful INTEGER NOT NULL, chaotic INTEGER NOT NULL,
            annoying INTEGER NOT NULL, monotonous INTEGER NOT NULL, uneventful INTEGER NOT NULL, calm INTEGER NOT NULL,
            rt_ms INTEGER, language TEXT, submitted_at TEXT NOT NULL)""")
    first = subprocess.run(["php", str(env["priv"] / "setup.php")], capture_output=True, text=True, check=True)
    assert "ratings.response_format added" in first.stdout
    assert "ratings item columns made nullable" in first.stdout
    second = subprocess.run(["php", str(env["priv"] / "setup.php")], capture_output=True, text=True, check=True)
    assert "added" not in second.stdout and "made nullable" not in second.stdout


def test_circumplex_point_stored_with_null_items(env):
    """In circumplex mode, valid (x, y) is stored in iso_pleasant/iso_eventful and item columns remain NULL."""
    set_setting(env, "paq.response_format", "circumplex")
    pid, pres_id = start_session(env)
    s, r = call(env, "response", "POST", {
        "participant_id": pid, "presentation_id": pres_id,
        "iso_pleasant": 0.42, "iso_eventful": -0.35, "noticed_sounds": ["birds"], "comfort": 4, "language": "en", "rt_ms": 1200,
    })
    assert s == 200
    rows = sql(env, f"SELECT response_format, iso_pleasant, iso_eventful, {', '.join(PAQ_KEYS)} FROM ratings WHERE presentation_id = ?", pres_id)
    assert len(rows) == 1
    assert rows[0][0] == "circumplex"
    assert rows[0][1] == pytest.approx(0.42)
    assert rows[0][2] == pytest.approx(-0.35)
    assert all(v is None for v in rows[0][3:])


@pytest.mark.parametrize("payload", [
    {},
    {"iso_pleasant": 0.5},
    {"iso_eventful": 0.5},
    {"iso_pleasant": "0.5", "iso_eventful": 0.0},
    {"iso_pleasant": 1.2, "iso_eventful": 0.0},
    {"iso_pleasant": 0.0, "iso_eventful": -1.01},
    {"iso_pleasant": True, "iso_eventful": 0.0},
])
def test_circumplex_rejects_missing_or_out_of_range(env, payload):
    """Out-of-range, missing, or non-numeric coordinates return 400."""
    set_setting(env, "paq.response_format", "circumplex")
    pid, pres_id = start_session(env)
    s, _ = call(env, "response", "POST", {"participant_id": pid, "presentation_id": pres_id, **payload})
    assert s == 400


def test_items_mode_unchanged_and_per_group_override(env):
    """Items mode works as before and can coexist with a circumplex group in the same study."""
    set_setting(env, "paq.response_format", "items")
    set_setting(env, "stimuli.require_full_play", False)
    sql(env, "INSERT INTO group_settings (skey, svalue, updated_at, gcode) VALUES ('paq.response_format', '\"circumplex\"', 'x', 'OPENCODE')")

    # Default group: items mode
    pid_items, pres_items = start_session(env, "TSTGCODE")
    s1, _ = call(env, "response", "POST", {
        "participant_id": pid_items, "presentation_id": pres_items,
        "ratings": {k: 4 for k in PAQ_KEYS}, "noticed_sounds": ["birds"], "comfort": 4, "language": "en",
    })
    assert s1 == 200

    # OPENCODE group: circumplex mode
    pid_circ, pres_circ = start_session(env, "OPENCODE")
    s2, _ = call(env, "response", "POST", {
        "participant_id": pid_circ, "presentation_id": pres_circ,
        "iso_pleasant": -0.25, "iso_eventful": 0.75, "noticed_sounds": ["birds"], "comfort": 4, "language": "en",
    })
    assert s2 == 200

    # CSV export includes response_format and handles NULL item cells cleanly
    op = admin(env)
    with op.open(f"{env['url']}/report.php?download=ratings&include_test=1&include_unfinished=1") as r:
        assert r.status == 200
        body = r.read().decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(body)))
    assert "response_format" in rows[0]
    r_items = next(x for x in rows if x["participant_id"] == pid_items)
    r_circ = next(x for x in rows if x["participant_id"] == pid_circ)
    assert r_items["response_format"] == "items" and r_items["pleasant"] == "4"
    assert r_circ["response_format"] == "circumplex" and r_circ["pleasant"] == ""
    assert float(r_circ["iso_pleasant"]) == pytest.approx(-0.25)

    # Report page renders with mixed rows without PHP errors
    with op.open(f"{env['url']}/report.php?include_test=1&include_unfinished=1") as r:
        page = r.read().decode()
    assert '"iso_items"' in page and '"iso_circumplex"' in page
