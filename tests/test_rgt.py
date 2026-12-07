"""Tests of the repertory grid module against the PHP built-in server and a temporary SQLite database."""
from __future__ import annotations

import csv
import io
import json
import sqlite3
import urllib.error
import urllib.parse
import urllib.request

import pytest

TESTGRP = "TSTG-CODE"        # group "test": min_play_fraction = 0
OPEN = "OPEN-CODE"          # normal group, no maximum: listening is enforced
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
def rgt_on(env):
    """The study runs the RGT module with 7 of the 10 clips."""
    sql(env, "INSERT OR REPLACE INTO settings (skey, svalue, updated_at) VALUES ('modules.enabled', '[\"rgt\"]', 'x')")
    sql(env, "DELETE FROM clip_use WHERE module_id = 'rgt'")
    for i in range(1, 8):
        sql(env, "INSERT INTO clip_use (clip_id, module_id) VALUES (?, 'rgt')", i)


def session(env, code=TESTGRP, token=None, **extra):
    body = {"language": "en", "access_code": code, **extra}
    return call(env, "session", "POST", body, token=token)


def hear(env, pid, triad):
    for c in triad["clips"]:
        for ev in ("play", "ended"):
            assert call(env, "play", "POST", {"participant_id": pid, "triad_id": triad["triad_id"],
                                              "position": c["position"], "event": ev, "at_ms": 1})[0] == 200


def answer(env, pid, triad, sim="quiet", con="loud", token=None, **extra):
    return call(env, "response", "POST", {"participant_id": pid, "triad_id": triad["triad_id"], "pair": ["A", "B"],
                                          "similarity_pole": sim, "contrast_pole": con, **extra}, token=token)


def test_config_is_the_rgt_config(env):
    s, cfg = call(env, "config", c=TESTGRP)
    assert s == 200 and cfg["module"] == "rgt" and cfg["module_enabled"] is True
    assert cfg["labels"]["max_chars"] == 60 and cfg["similarity"]["backend"] in ("embedding", "text")
    assert "items" not in cfg                                      # nothing of the PAQ


def test_session_builds_triads_that_cover_all_pairs(env):
    s, res = session(env)
    assert s == 200 and res["mode"] == "online" and res["volume_url"].startswith("audio/")
    rows = sql(env, "SELECT pos_a, pos_b, pos_c FROM rgt_triads WHERE participant_id = ? ORDER BY order_index", res["participant_id"])
    assert len(rows) == 7                                          # 7 clips: the Fano plane, every pair exactly once
    pairs = {frozenset(p) for r in rows for p in ((r[0], r[1]), (r[0], r[2]), (r[1], r[2]))}
    assert len(pairs) == 21 and {c for r in rows for c in r} == {1, 2, 3, 4, 5, 6, 7}


def test_test_group_skips_the_listening_check(env):
    assert call(env, "config", c=TESTGRP)[1]["test_group"] is True
    pid = session(env)[1]["participant_id"]
    triad = call(env, "next", pid=pid)[1]["triad"]
    assert answer(env, pid, triad)[0] == 200                       # no clip played
    pid = session(env, code=OPEN)[1]["participant_id"]             # a normal group
    triad = call(env, "next", pid=pid)[1]["triad"]
    assert answer(env, pid, triad)[0] == 400


def test_listening_is_required_in_normal_groups(env):
    pid = session(env, code=OPEN)[1]["participant_id"]
    triad = call(env, "next", pid=pid)[1]["triad"]
    s, r = answer(env, pid, triad)
    assert s == 400 and "played" in r["detail"]                    # no clip was played


def test_answers_are_checked(env):
    pid = session(env)[1]["participant_id"]
    triad = call(env, "next", pid=pid)[1]["triad"]
    assert triad["n_done"] == 0 and [c["position"] for c in triad["clips"]] == ["A", "B", "C"]
    hear(env, pid, triad)
    assert answer(env, pid, triad, sim="", con="loud")[0] == 400   # empty pole
    assert answer(env, pid, triad, sim="x" * 61)[0] == 400         # longer than max_chars
    s, r = call(env, "response", "POST", {"participant_id": pid, "triad_id": triad["triad_id"], "pair": ["A", "A"],
                                          "similarity_pole": "a", "contrast_pole": "b"})
    assert s == 400
    s, r = answer(env, pid, triad)
    assert s == 200 and r["construct_id"] and r["done"] is False and "earlier_constructs" not in r
    assert answer(env, pid, triad)[0] == 409                       # a triad is answered once
    assert call(env, "play", "POST", {"participant_id": pid, "triad_id": triad["triad_id"], "position": "A", "event": "bad"})[0] == 400
    nxt = call(env, "next", pid=pid)[1]["triad"]
    assert nxt["triad_id"] != triad["triad_id"] and nxt["n_done"] == 1


def test_repetition_and_saturation_stop(env):
    pid = session(env)[1]["participant_id"]
    reasons = []
    for _ in range(8):
        nxt = call(env, "next", pid=pid)[1]
        if nxt["done"]:
            break
        hear(env, pid, nxt["triad"])
        s, r = answer(env, pid, nxt["triad"])                      # the same poles every time
        reasons.append(r["stop_reason"])
        if r["done"]:
            break
    new = sql(env, "SELECT auto_is_new FROM rgt_constructs WHERE participant_id = ? ORDER BY construct_id", pid)
    assert [n[0] for n in new] == [1, 0, 0, 0, 0, 0]               # only the first is new
    assert reasons[-1] == "saturation" and len(reasons) == 6       # min_triads 6, then 3 not new in a row
    assert sql(env, "SELECT stop_reason FROM rgt_participants WHERE participant_id = ?", pid) == [("saturation",)]
    assert call(env, "next", pid=pid)[1] == {"done": True, "stop_reason": "saturation"}


def test_swapped_poles_count_as_repetition(env):
    pid = session(env)[1]["participant_id"]
    for sim, con in (("quiet", "loud"), ("loud", "quiet")):
        t = call(env, "next", pid=pid)[1]["triad"]
        hear(env, pid, t)
        assert answer(env, pid, t, sim=sim, con=con)[0] == 200
    assert [r[0] for r in sql(env, "SELECT auto_is_new FROM rgt_constructs WHERE participant_id = ? ORDER BY construct_id", pid)] == [1, 0]


def test_no_difference_button(env):
    pid = session(env)[1]["participant_id"]
    t = call(env, "next", pid=pid)[1]["triad"]
    hear(env, pid, t)
    s, r = call(env, "response", "POST", {"participant_id": pid, "triad_id": t["triad_id"], "no_difference": True})
    assert s == 200 and r["construct_id"] is None
    assert sql(env, "SELECT no_difference, pair_a FROM rgt_responses r JOIN rgt_triads t USING (triad_id) WHERE t.participant_id = ?", pid) == [(1, None)]


def test_interviewer_mode(env):
    assert session(env, token="wrong")[0] == 403
    s, res = session(env, token=PASSWORD)
    assert s == 200 and res["mode"] == "interviewer"
    pid = res["participant_id"]
    t = call(env, "next", pid=pid)[1]["triad"]
    hear(env, pid, t)
    s, r = answer(env, pid, t, token=PASSWORD)
    assert s == 200 and r["earlier_constructs"] == []
    assert "auto_is_new" not in json.dumps(r)                      # the automatic judgement stays hidden
    cid = r["construct_id"]
    body = {"participant_id": pid, "construct_id": cid, "judged_new": True, "note": "ok"}
    assert call(env, "judgement", "POST", body)[0] == 403         # needs the password
    assert call(env, "judgement", "POST", body, token=PASSWORD)[0] == 200
    assert sql(env, "SELECT judged_new, note FROM rgt_judgements WHERE construct_id = ?", cid) == [(1, "ok")]
    # the judgement of another participant's construct is refused
    other = session(env)[1]["participant_id"]
    assert call(env, "judgement", "POST", {**body, "participant_id": other}, token=PASSWORD)[0] == 404


def test_needs_three_clips(env):
    sql(env, "DELETE FROM clip_use WHERE module_id = 'rgt' AND clip_id > 2")
    try:
        assert session(env)[0] == 503
    finally:
        for i in range(3, 8):
            sql(env, "INSERT INTO clip_use (clip_id, module_id) VALUES (?, 'rgt')", i)


def test_code_uses_count_rgt_sessions(env):
    sql(env, "UPDATE settings SET svalue = svalue WHERE 0")
    assert call(env, "access", c="TEST-CODE")[1]["status"] == "ok"
    for _ in range(3):
        assert session(env, code="TEST-CODE")[0] == 200
    assert call(env, "access", c="TEST-CODE")[1]["status"] == "used_up"      # max_uses 3, counting RGT sessions


# ------------------------------------------------------------------ report and admin

import http.cookiejar
import re
import urllib.request as _ur


class Admin:
    def __init__(self, env):
        self.env = env
        self.op = _ur.build_opener(_ur.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.get("/report.php")
        self.post("/report.php", {"password": PASSWORD})

    def get(self, path):
        with self.op.open(self.env["url"] + path) as r:
            return r.status, r.read().decode("utf-8")

    def post(self, path, data):
        with self.op.open(self.env["url"] + path, urllib.parse.urlencode(data).encode()) as r:
            return r.status, r.read().decode("utf-8")


def rgt_data(html):
    """The data block of the grid report page (the page itself is drawn in the browser)."""
    return json.loads(re.search(r'id="report-data">(.*?)</script>', html, re.S).group(1))


def test_report_and_downloads(env):
    a = Admin(env)
    _, html = a.get("/report.php?module=rgt&include_test=1&include_unfinished=1")
    assert "Repertory grid" in html and "Results by group" in html
    d = rgt_data(html)
    assert d["opts"]["include_test"] is True and d["opts"]["include_unfinished"] is True
    labels = {r["sim"] for r in d["rows"]} | {r["con"] for r in d["rows"]}
    assert "quiet" in labels and "loud" in labels                       # constructs of the sessions above
    assert {p["stop"] for p in d["people"]} >= {"saturation"}
    assert any(p["is_test"] for p in d["people"]) and set(d["all_groups"]) == {p["group"] for p in d["people"]}
    assert all(r["n"] >= 1 and len(r["shown"]) == 3 for r in d["rows"])    # no practice triads
    assert set(d["clips"]) >= {str(c) for r in d["rows"] for c in r["shown"]}
    d = rgt_data(a.get("/report.php?module=rgt")[1])                    # no option in the address: the page uses its defaults
    assert "include_test" not in d["opts"]
    s, csv_no_test = a.get("/report.php?download=rgt_constructs")
    lines_no_test = csv_no_test.lstrip("﻿").splitlines()
    assert lines_no_test[0].startswith("participant_id,person_id,external_id,group,mode")
    assert all(r["group"] != "test" for r in csv.DictReader(io.StringIO(csv_no_test.lstrip("\ufeff"))))
    s, csv_text = a.get("/report.php?download=rgt_constructs&include_test=1")
    lines = csv_text.lstrip("﻿").splitlines()
    assert lines[0].startswith("participant_id,person_id,external_id,group,mode") and len(lines) > 10
    assert "interviewer" in csv_text and "ok" in csv_text                # the interviewer's judgement and note
    s, csv_p_no_test = a.get("/report.php?download=rgt_participants")
    assert all(r["group"] != "test" for r in csv.DictReader(io.StringIO(csv_p_no_test.lstrip("\ufeff"))))
    s, csv_text = a.get("/report.php?download=rgt_participants&include_test=1")
    assert "user_agent" not in csv_text and "config_snapshot" not in csv_text
    assert any(r["group"] == "test" for r in csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff"))))
    _, tab = a.get("/admin.php?tab=report&module=rgt")
    assert "report.php?embed=1&amp;module=rgt" in tab
    _, over = a.get("/admin.php")
    assert "Repertory grid sessions started" in over and "7 clip(s) used by the Repertory grid module" in over


def test_delete_group_with_sessions_removes_rgt_data(env):
    a = Admin(env)
    n_sessions = sql(env, "SELECT COUNT(*) FROM rgt_participants WHERE access_code = 'TSTGCODE'")[0][0]
    n_all = sql(env, "SELECT COUNT(*) FROM rgt_participants")[0][0]
    assert 0 < n_sessions < n_all
    def post(fields):
        _, page = a.get("/admin.php?tab=groups")
        token = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        return a.post("/admin.php", {"csrf": token, "action": "delete_group", "code": "TSTGCODE", **fields})[1]
    assert "Not done" in post({})                                       # sessions exist: refused
    assert sql(env, "SELECT COUNT(*) FROM rgt_participants WHERE access_code = 'TSTGCODE'")[0][0] == n_sessions
    assert "its sessions deleted" in post({"with_sessions": "1", "understood": "1"})
    assert sql(env, "SELECT COUNT(*) FROM rgt_participants WHERE access_code = 'TSTGCODE'") == [(0,)]
    assert sql(env, "SELECT COUNT(*) FROM rgt_participants")[0][0] == n_all - n_sessions
    for t, col in (("rgt_triads", "participant_id"), ("rgt_constructs", "participant_id")):
        assert sql(env, f"SELECT COUNT(*) FROM {t} x LEFT JOIN rgt_participants p ON p.participant_id = x.{col} WHERE p.participant_id IS NULL") == [(0,)]
    assert sql(env, "SELECT COUNT(*) FROM rgt_responses r LEFT JOIN rgt_triads t ON t.triad_id = r.triad_id WHERE t.triad_id IS NULL") == [(0,)]
    assert sql(env, "SELECT COUNT(*) FROM rgt_judgements j LEFT JOIN rgt_constructs c ON c.construct_id = j.construct_id WHERE c.construct_id IS NULL") == [(0,)]
