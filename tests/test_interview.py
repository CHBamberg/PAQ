"""Interview step on the PAQ clip page, and the order of the modules (saved order of modules.enabled)."""
from __future__ import annotations

import json
import sqlite3
import urllib.error
import urllib.parse
import urllib.request

import pytest

TESTGRP = "TSTG-CODE"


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


def set_modules(env, mods):
    sql(env, "INSERT OR REPLACE INTO settings (skey, svalue, updated_at) VALUES ('modules.enabled', ?, 'x')", json.dumps(mods))


@pytest.fixture(scope="module", autouse=True)
def clips(env):
    sql(env, "DELETE FROM clip_use")
    for i in range(1, 6):
        sql(env, "INSERT INTO clip_use (clip_id, module_id) VALUES (?, 'paq')", i)
    yield
    set_modules(env, ["paq"])


def start(env):
    s, r = call(env, "session", "POST", {"language": "en", "access_code": TESTGRP, "module": "paq", "listening_device": "headphones",
                                         "listening_environment": "quiet", "age_group": "25-34", "gender": "na", "first_language": "en",
                                         "sound_expertise": "hobby", "residence": "city"})
    assert s == 200, r
    return r["participant_id"]


def test_steps_follow_the_saved_order(env):
    set_modules(env, ["interview", "paq"])
    pid = start(env)
    s, r = call(env, "next", pid=pid)
    assert r["item"]["steps"] == ["interview", "paq"]
    set_modules(env, ["paq", "interview"])
    s, r = call(env, "next", pid=pid)
    assert r["item"]["steps"] == ["paq", "interview"]
    set_modules(env, ["paq"])
    s, r = call(env, "next", pid=pid)
    assert r["item"]["steps"] == ["paq"]


def test_interview_is_no_block_of_its_own(env):
    set_modules(env, ["interview", "paq"])
    s, r = call(env, "config", c=TESTGRP)
    assert r["modules"] == ["paq"]


def test_interview_events_are_logged_and_exported(env):
    set_modules(env, ["interview", "paq"])
    pid = start(env)
    s, r = call(env, "next", pid=pid)
    prs = r["item"]["presentation_id"]
    assert call(env, "interview", "POST", {"participant_id": pid, "presentation_id": prs, "event": "bogus"})[0] == 400
    assert call(env, "interview", "POST", {"participant_id": pid, "presentation_id": prs, "event": "shown"})[0] == 200
    assert call(env, "interview", "POST", {"participant_id": pid, "presentation_id": prs, "event": "done"})[0] == 200
    assert [e[0] for e in sql(env, "SELECT event FROM interview_steps WHERE presentation_id = ? ORDER BY step_id", prs)] == ["shown", "done"]


def test_interview_route_refused_when_off(env):
    set_modules(env, ["paq"])
    pid = start(env)
    s, r = call(env, "next", pid=pid)
    prs = r["item"]["presentation_id"]
    assert call(env, "interview", "POST", {"participant_id": pid, "presentation_id": prs, "event": "shown"})[0] == 400


def test_other_clip_pages_unchanged_without_interview(env):
    set_modules(env, ["paq"])
    pid = start(env)
    assert call(env, "next", pid=pid)[1]["item"]["steps"] == ["paq"]


# ------------------------------------------------------------------ rating scales on the clip page (PRSS-SF, ROS)

PAQ_ALL = {k: 3 for k in ["pleasant", "vibrant", "eventful", "chaotic", "annoying", "monotonous", "uneventful", "calm"]}


def test_scales_are_listed_in_the_saved_order(env):
    set_modules(env, ["prss", "paq", "ros"])
    pid = start(env)
    it = call(env, "next", pid=pid)[1]["item"]
    assert it["steps"] == ["prss", "paq", "ros"]
    assert it["scales"]["prss"]["points"] == 7 and it["scales"]["prss"]["items"] == ["prss1", "prss2", "prss3", "prss4", "prss5"]
    assert len(it["scales"]["ros"]["items"]) == 6
    assert "interview" not in it["scales"]


def test_scale_answers_are_required_validated_and_stored(env):
    set_modules(env, ["paq", "prss", "ros"])
    pid = start(env)
    it = call(env, "next", pid=pid)[1]["item"]
    body = {"participant_id": pid, "presentation_id": it["presentation_id"], "ratings": PAQ_ALL, "language": "en", "rt_ms": 1000}
    assert call(env, "response", "POST", body)[0] == 400                                            # scales missing
    bad = {"prss": {f"prss{i}": 4 for i in range(1, 6)}, "ros": {f"ros{i}": 8 for i in range(1, 7)}}   # 8 is out of range
    assert call(env, "response", "POST", {**body, "scales": bad})[0] == 400
    assert sql(env, "SELECT COUNT(*) FROM ratings WHERE presentation_id = ?", it["presentation_id"])[0][0] == 0   # nothing half-saved
    ok = {"prss": {"prss1": 7, "prss2": 3, "prss3": 4, "prss4": 5, "prss5": 3}, "ros": {f"ros{i}": i for i in range(1, 7)}}
    assert call(env, "response", "POST", {**body, "scales": ok})[0] == 200
    rows = dict(((m, k), v) for m, k, v in sql(env, "SELECT module_id, item_key, value FROM scale_answers WHERE presentation_id = ?", it["presentation_id"]))
    assert rows[("prss", "prss1")] == 7 and rows[("ros", "ros6")] == 6 and len(rows) == 11


def test_scale_scores_in_the_ratings_csv(env):
    import http.cookiejar
    o = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    o.open(f"{env['url']}/report.php", data=urllib.parse.urlencode({"password": "secret-pw"}).encode()).read()
    text = o.open(f"{env['url']}/report.php?download=ratings&include_test=1").read().decode("utf-8-sig")
    import csv, io
    rows = list(csv.DictReader(io.StringIO(text)))
    row = [r for r in rows if r["prss1"] == "7"][0]
    assert row["prss_fascination"] == "5" and row["prss_being_away"] == "3" and row["prss_compatibility"] == "4" and row["prss_extent"] == "5"
    assert row["prss_total"] == "4.4"                                                              # (7+3+4+5+3)/5
    assert row["ros_relaxation_calmness"] == "3.333" and row["ros_attention_restoration"] == "2" and row["ros_clearing_thoughts"] == "4.5"
    assert row["ros_total"] == "3.5"



def test_report_groups_can_be_switched_off(env):
    import http.cookiejar
    import re
    o = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    o.open(f"{env['url']}/report.php", data=urllib.parse.urlencode({"password": "secret-pw"}).encode()).read()

    def data(query):
        html = o.open(f"{env['url']}/report.php?include_test=1&include_unfinished=1&{query}").read().decode()
        return json.loads(re.search(r"const D = (\{.*?\});\n", html, re.S).group(1))

    d = data("")
    assert "test" in d["all_groups"] and d["groups_on"] is None
    assert any(s["included"] for s in d["sessions"])                          # all groups on by default
    d = data("gsel=1")                                                        # every group switched off
    assert d["groups_on"] == [] and not any(s["included"] for s in d["sessions"]) and not d["results"]
    assert "test" in d["all_groups"]                                          # the list stays complete, so a group can be switched on again
    d = data("gsel=1&g[]=test")
    assert d["groups_on"] == ["test"] and any(s["included"] for s in d["sessions"])
    d = data("gsel=1&g[]=nonexistent")
    assert not any(s["included"] for s in d["sessions"])
    html = o.open(f"{env['url']}/report.php?module=rgt&include_test=1&include_unfinished=1&gsel=1&g[]=nonexistent").read().decode()
    rd = json.loads(re.search(r'id="report-data">(.*?)</script>', html, re.S).group(1))
    assert rd["opts"]["groups"] == ["nonexistent"]   # the grid report accepts the same filter
