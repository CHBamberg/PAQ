"""Several modules in one link: the PAQ, then the repertory grid, with one person_id linking the sessions."""
from __future__ import annotations

import json
import sqlite3
import urllib.error
import urllib.parse
import urllib.request

import pytest

KEYS = ["pleasant", "vibrant", "eventful", "chaotic", "annoying", "monotonous", "uneventful", "calm"]
TESTGRP = "TSTG-CODE"       # test group: listening is not enforced
CODE3 = "TEST-CODE"         # group "pilot", at most 3 persons
PASSWORD = "secret-pw"


def call(env, route, method="GET", body=None, token=None, **query):
    q = urllib.parse.urlencode({"r": route, **query})
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Interviewer-Token"] = token
    req = urllib.request.Request(f"{env['url']}/api.php?{q}", method=method, headers=headers,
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


@pytest.fixture(scope="module", autouse=True)
def both_on(env):
    sql(env, "INSERT OR REPLACE INTO settings (skey, svalue, updated_at) VALUES ('modules.enabled', '[\"paq\",\"rgt\"]', 'x')")
    sql(env, "INSERT OR REPLACE INTO settings (skey, svalue, updated_at) VALUES ('stimuli.clips_per_participant', '3', 'x')")
    sql(env, "DELETE FROM clip_use")
    for i in range(1, 6):
        sql(env, "INSERT INTO clip_use (clip_id, module_id) VALUES (?, 'paq')", i)
        sql(env, "INSERT INTO clip_use (clip_id, module_id) VALUES (?, 'rgt')", i)


def session(env, module, code=TESTGRP, person=None, token=None):
    body = {"language": "en", "access_code": code, "module": module, "listening_device": "headphones",
            "listening_environment": "quiet", "age_group": "25-34", "gender": "na", "first_language": "en",
            "sound_expertise": "hobby", "residence": "city"}
    if person:
        body["person_id"] = person
    return call(env, "session", "POST", body, token=token)


def finish_paq(env, pid):
    while True:
        r = call(env, "next", pid=pid)[1]
        if r["done"]:
            return
        s, _ = call(env, "response", "POST", {"participant_id": pid, "presentation_id": r["item"]["presentation_id"],
                                              "ratings": {k: 3 for k in KEYS}, "noticed_sounds": ["birds"],
                                              "comfort": 4, "language": "en", "rt_ms": 100})
        assert s == 200


def finish_rgt(env, pid):
    while True:
        r = call(env, "next", pid=pid)[1]
        if r["done"]:
            return
        s, _ = call(env, "response", "POST", {"participant_id": pid, "triad_id": r["triad"]["triad_id"], "no_difference": True})
        assert s == 200


def test_config_lists_both_modules(env):
    s, cfg = call(env, "config", c=TESTGRP)
    assert cfg["module"] == "paq" and cfg["modules"] == ["paq", "rgt"] and cfg["interviewer_enabled"] is True
    s, cfg = call(env, "config", c=TESTGRP, module="rgt")
    assert cfg["module"] == "rgt" and cfg["modules"] == ["paq", "rgt"] and "labels" in cfg
    assert call(env, "config", c=TESTGRP, module="nope")[0] == 400


def test_sessions_of_one_person_are_linked(env):
    pid1 = session(env, "paq")[1]["participant_id"]
    assert call(env, "state", pid=pid1)[1]["module"] == "paq"
    # the second part cannot start before the first is finished, nor for another group
    assert session(env, "rgt", person=pid1)[0] == 409
    finish_paq(env, pid1)
    assert session(env, "rgt", person=pid1, code=CODE3)[0] == 403
    assert session(env, "rgt", person="P-nobody")[0] == 404
    s, res = session(env, "rgt", person=pid1)
    assert s == 200
    pid2 = res["participant_id"]
    assert call(env, "state", pid=pid2)[1]["module"] == "rgt"
    assert sql(env, "SELECT person_id FROM participants WHERE participant_id=?", pid1) == [(pid1,)]
    assert sql(env, "SELECT person_id FROM rgt_participants WHERE participant_id=?", pid2) == [(pid1,)]
    finish_rgt(env, pid2)
    assert call(env, "state", pid=pid2)[1]["finished"] is True


def test_a_person_with_both_modules_is_one_use_of_the_code(env):
    assert call(env, "access", c=CODE3)[1]["status"] == "ok"
    pid1 = session(env, "paq", code=CODE3)[1]["participant_id"]
    sql(env, "UPDATE participants SET finished_at = '2026-01-01T00:00:00Z' WHERE participant_id = ?", pid1)
    assert session(env, "rgt", code=CODE3, person=pid1)[0] == 200          # not blocked, although it is the 2nd session
    for _ in range(2):
        assert session(env, "paq", code=CODE3)[0] == 200
    assert call(env, "access", c=CODE3)[1]["status"] == "used_up"          # 3 persons, 4 sessions
    assert session(env, "paq", code=CODE3)[0] == 403


def test_interviewer_password_check(env):
    assert call(env, "interviewer_check", token="wrong")[1] == {"ok": False}
    assert call(env, "interviewer_check", token=PASSWORD)[1] == {"ok": True}
    assert call(env, "interviewer_check")[1] == {"ok": False}


def test_participants_csv_has_person_id(env):
    import http.cookiejar
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    op.open(env["url"] + "/report.php")
    op.open(urllib.request.Request(env["url"] + "/report.php", urllib.parse.urlencode({"password": PASSWORD}).encode()))
    for what in ("participants", "ratings", "rgt_participants", "rgt_constructs"):
        text = op.open(env["url"] + f"/report.php?download={what}").read().decode("utf-8-sig")
        assert text.splitlines()[0].split(",")[1] == "person_id", what
