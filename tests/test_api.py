"""End-to-end tests of the PAQ study against the PHP built-in server and a temporary SQLite database.

    pip install pytest
    pytest tests/

Needs the `php` command line (8.1+, with pdo_sqlite and mbstring). Nothing in the repository is changed:
public/ and private/ are copied to a temporary folder, with a config.local.ini that switches to SQLite.
"""
from __future__ import annotations

import csv
import http.cookiejar
import io
import json
import shutil
import socket
import sqlite3
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
KEYS = ["pleasant", "vibrant", "eventful", "chaotic", "annoying", "monotonous", "uneventful", "calm"]
CODE = "TEST-CODE"      # group "pilot"
LIMITED = "LIMT-CODE"    # group "limited" (2 sessions per IP and hour)
TESTGRP = "TSTG-CODE"    # group "test"
PASSWORD = "secret-pw"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    base = tmp_path_factory.mktemp("paq")
    shutil.copytree(ROOT / "public", base / "public", ignore=shutil.ignore_patterns("audio", "private_path.php"))
    shutil.copytree(ROOT / "private", base / "private",
                    ignore=shutil.ignore_patterns("db", "dumps", "db_credentials.ini", "headphone_manifest.csv",
                                                  "admin_token.hash", "access_codes.csv", "ip_salt.key", "config.local.ini"))
    priv = base / "private"
    (priv / "config.local.ini").write_text(
        '[server]\ndb_driver = "sqlite"\ndb_path = "db/test.sqlite"\n'
        '[stimuli]\nclip_duration_s = 2\n'
        '[access]\nrequire_code = true\nmin_play_fraction = 0.5\nmax_sessions_per_ip_hour = 100\n'
        'site_url = "http://example.test/paq/"\n'
        '[attention]\nenabled = true\nn_repeats = 1\nmin_gap = 3\n'
        '[interface]\ndemographics = true\nlistening_situation = true\n'
        '[group.limited]\naccess.max_sessions_per_ip_hour = 2\n'
        '[group.test]\naccess.min_play_fraction = 0\n')
    (priv / "headphone_manifest.csv").write_text("filename,target\nhp_a.wav,1\nhp_b.wav,2\nhp_c.wav,3\n")
    (priv / "access_codes.csv").write_text(
        "code,max_uses,valid_until,note\n"
        f"TESTCODE,3,,pilot\nLIMTCODE,0,,limited\nTSTGCODE,0,,test\nOLDCODE1,0,2000-01-01,old\n")
    pw_hash = subprocess.run(["php", "-r", f"echo password_hash('{PASSWORD}', PASSWORD_DEFAULT);"],
                             capture_output=True, text=True, check=True).stdout
    (priv / "admin_token.hash").write_text(pw_hash)
    out = subprocess.run(["php", str(priv / "setup.php"), "--public-dir", str(base / "public")], capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr
    port = free_port()
    proc = subprocess.Popen(["php", "-S", f"127.0.0.1:{port}", "-t", str(base / "public")],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    yield {"base": base, "url": f"http://127.0.0.1:{port}", "db": priv / "db" / "test.sqlite", "priv": priv}
    proc.terminate()
    proc.wait(timeout=5)


def call(env, route, method="GET", body=None, **query):
    q = urllib.parse.urlencode({"r": route, **query})
    req = urllib.request.Request(f"{env['url']}/api.php?{q}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def start(env, code=CODE, **extra):
    body = {"language": "en", "access_code": code, "listening_device": "headphones",
            "listening_environment": "quiet", "age_group": "25-34", "gender": "na",
            "first_language": "other", "first_language_other": "Italian", "sound_expertise": "hobby",
            "residence": "city", "headphones_model": "Test 1", "hearing_problems": "no", **extra}
    return call(env, "session", "POST", body)


def sql(env, query, args=()):
    con = sqlite3.connect(env["db"])
    con.row_factory = sqlite3.Row
    try:
        return con.execute(query, args).fetchall()
    finally:
        con.close()


def pass_headphones(env, pid):
    seq = json.loads(sql(env, "SELECT headphone_sequence FROM participants WHERE participant_id=?", (pid,))[0][0])
    return call(env, "headphone", "POST", {"answers": [s["target"] for s in seq]}, pid=pid)


def rate(env, pid, item, ratings=None, wait=True):
    pres = item["presentation_id"]
    call(env, "play", "POST", {"participant_id": pid, "presentation_id": pres, "event": "play", "at_ms": 0})
    if wait:
        time.sleep(1.1)       # min_play_fraction 0.5 of 2 s
    call(env, "play", "POST", {"participant_id": pid, "presentation_id": pres, "event": "ended", "at_ms": 2000})
    r = ratings or {k: 3 for k in KEYS}
    return call(env, "response", "POST", {"participant_id": pid, "presentation_id": pres, "ratings": r,
                                          "language": "en", "rt_ms": 5000})


# ------------------------------------------------------------------ basics

def test_health(env):
    s, d = call(env, "health")
    assert s == 200 and d["ok"] is True


def test_config_is_public_safe(env):
    s, d = call(env, "config")
    assert s == 200
    assert [i["key"] for i in d["items"]] == KEYS
    assert set(d["items"][0]["terms"]) == {"de", "en"}
    text = json.dumps(d)
    assert "label" not in text and "db_" not in text


def test_access_codes(env):
    assert call(env, "access", c="")[1]["status"] == "missing"
    assert call(env, "access", c="NOPE")[1]["status"] == "invalid"
    assert call(env, "access", c="OLD-CODE1")[1]["status"] == "expired"
    assert call(env, "access", c="test-code")[1]["status"] == "ok"


def test_session_needs_valid_code(env):
    s, d = start(env, code="")
    assert s == 403 and d["detail"] == "access_code_missing"
    s, d = start(env, code="WRONG")
    assert s == 403 and d["detail"] == "access_code_invalid"
    s, d = start(env, language="fr")
    assert s == 400


# ------------------------------------------------------------------ a complete session

def test_full_session(env):
    s, d = start(env)
    assert s == 200
    pid = d["participant_id"]
    assert len(d["headphone_trials"]) == 6
    assert "target" not in json.dumps(d)                      # answer key stays on the server

    # recordings cannot be fetched before the headphone check is passed
    assert call(env, "next", pid=pid)[0] == 409
    assert pass_headphones(env, pid)[1]["passed"] is True

    plan = sql(env, "SELECT * FROM presentations WHERE participant_id=? ORDER BY order_index", (pid,))
    assert len(plan) == 11                                   # 10 clips + 1 repeat (attention check)
    reps = [p for p in plan if p["is_repeat"]]
    assert len(reps) == 1
    orig = [p for p in plan if p["presentation_id"] == reps[0]["repeat_of"]][0]
    assert reps[0]["clip_id"] == orig["clip_id"] and reps[0]["order_index"] - orig["order_index"] >= 3
    assert sorted(json.loads(plan[0]["item_order"])) == sorted(KEYS)

    # demographics are stored
    row = sql(env, "SELECT * FROM participants WHERE participant_id=?", (pid,))[0]
    assert (row["age_group"], row["first_language_other"], row["sound_expertise"], row["access_code"]) == ("25-34", "Italian", "hobby", "TESTCODE")

    # first recording: answer refused before playing, and when the end came too early
    s, d = call(env, "next", pid=pid)
    item = d["item"]
    assert item["n_done"] == 0 and item["n_total"] == 11 and item["url"].startswith("audio/")
    s, d = call(env, "response", "POST", {"participant_id": pid, "presentation_id": item["presentation_id"], "ratings": {k: 3 for k in KEYS}})
    assert s == 400 and "played" in d["detail"]
    call(env, "play", "POST", {"participant_id": pid, "presentation_id": item["presentation_id"], "event": "play", "at_ms": 0})
    call(env, "play", "POST", {"participant_id": pid, "presentation_id": item["presentation_id"], "event": "ended", "at_ms": 0})
    s, d = call(env, "response", "POST", {"participant_id": pid, "presentation_id": item["presentation_id"], "ratings": {k: 3 for k in KEYS}})
    assert s == 400                                          # "ended" came after 0 s, not after half of the clip
    time.sleep(1.1)
    call(env, "play", "POST", {"participant_id": pid, "presentation_id": item["presentation_id"], "event": "ended", "at_ms": 2000})

    # invalid ratings
    for bad in ({**{k: 3 for k in KEYS}, "calm": 0}, {**{k: 3 for k in KEYS}, "calm": 6}, {"pleasant": 3},
                {**{k: 3 for k in KEYS}, "calm": "3"}, {**{k: 3 for k in KEYS}, "calm": 2.5}):
        s, d = call(env, "response", "POST", {"participant_id": pid, "presentation_id": item["presentation_id"], "ratings": bad})
        assert s == 400, bad
    good = {k: i % 5 + 1 for i, k in enumerate(KEYS)}
    s, d = call(env, "response", "POST", {"participant_id": pid, "presentation_id": item["presentation_id"], "ratings": good, "language": "en", "rt_ms": 4000})
    assert s == 200 and d["done"] is False
    s, d = call(env, "response", "POST", {"participant_id": pid, "presentation_id": item["presentation_id"], "ratings": good})
    assert s == 409                                          # no second answer for the same presentation
    saved = sql(env, "SELECT * FROM ratings WHERE presentation_id=?", (item["presentation_id"],))[0]
    assert [saved[k] for k in KEYS] == [good[k] for k in KEYS]

    # the rest
    done = False
    for n in range(1, 11):
        s, d = call(env, "next", pid=pid)
        assert d["done"] is False and d["item"]["n_done"] == n
        s, d = rate(env, pid, d["item"])
        assert s == 200
        done = d["done"]
    assert done is True
    assert call(env, "next", pid=pid)[1] == {"done": True, "stop_reason": "completed"}
    assert sql(env, "SELECT stop_reason FROM participants WHERE participant_id=?", (pid,))[0][0] == "completed"
    assert call(env, "state", pid=pid)[1]["finished"] is True


def test_headphone_fail_ends_session(env):
    pid = start(env)[1]["participant_id"]
    seq = json.loads(sql(env, "SELECT headphone_sequence FROM participants WHERE participant_id=?", (pid,))[0][0])
    wrong = [(s["target"] % 3) + 1 for s in seq]
    assert call(env, "headphone", "POST", {"answers": wrong}, pid=pid)[1]["passed"] is False
    assert sql(env, "SELECT stop_reason FROM participants WHERE participant_id=?", (pid,))[0][0] == "headphone_check"
    assert call(env, "next", pid=pid)[1]["done"] is True


def test_max_uses_of_code(env):
    # TESTCODE allows 3 sessions; test_full_session, headphone_fail and this one use them
    s1 = start(env)[0]
    s2 = start(env)
    assert s1 == 200 and s2[0] == 403 and s2[1]["detail"] == "access_code_used_up"


def test_group_overrides_and_ip_limit(env):
    # [group.limited] sets max_sessions_per_ip_hour = 2; this IP has started more sessions already
    s, d = start(env, code=LIMITED)
    assert s == 429
    # [group.test] sets min_play_fraction = 0: "ended" right after "play" is accepted
    pid = start(env, code=TESTGRP)[1]["participant_id"]
    pass_headphones(env, pid)
    item = call(env, "next", pid=pid)[1]["item"]
    assert rate(env, pid, item, wait=False)[0] == 200
    assert call(env, "config", c=TESTGRP)[1]["group"] == "test"


def test_no_session_for_unknown_participant(env):
    assert call(env, "next", pid="P-nope")[0] == 404
    assert call(env, "response", "POST", {"participant_id": "P-nope", "presentation_id": 1, "ratings": {}})[0] == 404


# ------------------------------------------------------------------ ISO projection

def test_iso_function(env):
    php = ("require 'private/lib/config.php'; require 'private/lib/core.php';"
           "$a = PAQ_DEFAULT_ANGLES;"
           "$v = array_fill_keys(PAQ_KEYS, 3); $v['pleasant']=5; $v['annoying']=1;"
           "echo json_encode(paq_iso($v, $a));"
           "$w = array_fill_keys(PAQ_KEYS, 3); $w['eventful']=5; $w['uneventful']=1;"
           "echo json_encode(paq_iso($w, $a));"
           "echo json_encode(paq_iso(array_fill_keys(PAQ_KEYS, 5), $a));")
    out = subprocess.run(["php", "-r", php], cwd=env["base"], capture_output=True, text=True, check=True).stdout
    p, e, z = out.replace("][", "]|[").split("|")
    # ISO/TS 12913-3: P = ((p-a) + cos45 (c-ch) + cos45 (v-m)) / (4 + sqrt(32))
    expected = round(4 / (4 + 32 ** 0.5), 4)
    assert json.loads(p) == [expected, 0.0]
    assert json.loads(e) == [0.0, expected]                            # same formula on the eventful axis
    assert json.loads(z) == [0.0, 0.0]                                 # all items "strongly agree": opposite items cancel


# ------------------------------------------------------------------ report

def opener():
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def test_report_needs_login_and_downloads(env):
    o = opener()
    html = o.open(f"{env['url']}/report.php").read().decode()
    assert "Admin password" in html and "PAQ study" not in html
    assert "Wrong password" in o.open(f"{env['url']}/report.php", data=b"password=bad").read().decode()
    body = urllib.request.urlopen(f"{env['url']}/report.php?download=ratings").read().decode()
    assert "Admin password" in body and "iso_pleasant" not in body      # no data without login


def test_report_after_login(env):
    o = opener()
    page = o.open(f"{env['url']}/report.php", data=urllib.parse.urlencode({"password": PASSWORD}).encode()).read().decode()
    assert "PAQ study" in page and "const D = {" in page
    data = json.loads(page.split("const D = ", 1)[1].split(";\nconst $", 1)[0])
    assert data["kpi"]["started"] >= 3
    assert data["kpi"]["finished"] >= 1
    assert any(c["group"] == "pilot" for c in data["codes"])
    assert any(w.startswith("unverified_terms:de") for w in data["warnings"])
    # results contain the finished 'pilot' session, not the 'test' group
    assert "pilot" in data["results"] and "test" not in data["results"]
    assert all(r["n"] >= 1 for r in data["results"]["pilot"])

    ratings = o.open(f"{env['url']}/report.php?download=ratings").read().decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(ratings)))
    assert len(rows) >= 11 and "iso_pleasant" in rows[0]
    assert all(-1 <= float(r["iso_pleasant"]) <= 1 for r in rows)
    parts = o.open(f"{env['url']}/report.php?download=participants").read().decode("utf-8-sig")
    assert "user_agent" not in parts.splitlines()[0]

    # a new group through the form needs the CSRF token of the session
    token = page.split('name="csrf" value="', 1)[1].split('"', 1)[0]
    form = urllib.parse.urlencode({"action": "add_group", "csrf": "wrong", "name": "Seminar", "max": "5", "until": ""}).encode()
    o.open(f"{env['url']}/report.php", data=form).read()
    assert "Seminar" not in (env["priv"] / "access_codes.csv").read_text()
    form = urllib.parse.urlencode({"action": "add_group", "csrf": token, "name": "Seminar", "max": "5", "until": ""}).encode()
    after = o.open(f"{env['url']}/report.php", data=form).read().decode()
    assert "Seminar" in (env["priv"] / "access_codes.csv").read_text()
    assert "New group" in after


def test_private_folder_not_served(env):
    for path in ("config.ini", "private/config.ini", "../private/config.ini"):
        try:
            r = urllib.request.urlopen(f"{env['url']}/{path}")
            assert False, f"{path} served with status {r.status}"
        except urllib.error.HTTPError as e:
            assert e.code == 404
