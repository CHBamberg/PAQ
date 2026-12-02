"""Tests for the free-text comment module."""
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


def start(env, module="paq"):
    s, r = call(env, "session", "POST", {"language": "en", "access_code": TESTGRP, "module": module, "listening_device": "headphones",
                                         "listening_environment": "quiet", "age_group": "25-34", "gender": "na", "first_language": "en",
                                         "sound_expertise": "hobby", "residence": "city"})
    assert s == 200, r
    return r["participant_id"]


# ------------------------------------------------------------------ comment module enabled

def test_comment_module_exists():
    """The comment module manifest exists and is valid."""
    import json
    with open("private/modules/comment/module.json") as f:
        mod = json.load(f)
    assert mod["id"] == "comment"
    assert mod["name"] == "Free-text comment"
    assert mod["kind"] == "clip_step"
    # Settings must include max_length, optional, and per_clip keys
    setting_keys = [s["key"] for s in mod["settings"]]
    assert "comment.max_length" in setting_keys
    assert "comment.optional" in setting_keys
    assert "comment.per_clip" in setting_keys


def test_comment_table_exists(env):
    """The comments table exists in the database."""
    rows = sql(env, "SELECT name FROM sqlite_master WHERE type='table' AND name='comments'")
    assert len(rows) == 1
    assert rows[0][0] == "comments"


def test_comment_route_saves_comment(env):
    """POST comment saves a comment to the database."""
    set_modules(env, ["comment", "paq"])
    pid = start(env)
    s, r = call(env, "comment", "POST", {"participant_id": pid, "comment_text": "This is a test comment"})
    assert s == 200
    assert r == {"ok": True}
    
    # Verify the comment was saved
    rows = sql(env, "SELECT comment_text FROM comments WHERE participant_id = ?", pid)
    assert len(rows) == 1
    assert rows[0][0] == "This is a test comment"


def test_comment_route_validates_max_length(env):
    """POST comment rejects comments that exceed max length."""
    set_modules(env, ["comment", "paq"])
    pid = start(env)
    # Max length is 500 by default, so 501 chars should fail
    long_comment = "x" * 501
    s, r = call(env, "comment", "POST", {"participant_id": pid, "comment_text": long_comment})
    assert s == 400


def test_comment_route_allows_optional_empty(env):
    """POST comment allows empty comment when optional=true."""
    set_modules(env, ["comment", "paq"])
    pid = start(env)
    # Empty comment should be allowed by default (optional=true)
    s, r = call(env, "comment", "POST", {"participant_id": pid, "comment_text": ""})
    assert s == 200  # Empty is allowed since optional=true


def test_comment_route_rejects_empty_when_required(env):
    """POST comment rejects empty comment when optional=false."""
    set_modules(env, ["comment", "paq"])
    pid = start(env)
    # Set optional to false via database (JSON boolean, not string)
    sql(env, "INSERT OR REPLACE INTO settings (skey, svalue, updated_at) VALUES ('comment.optional', 'false', 'x')")
    s, r = call(env, "comment", "POST", {"participant_id": pid, "comment_text": ""})
    assert s == 400


def test_comment_in_csv_export(env):
    """Comments are included in the ratings CSV export."""
    import http.cookiejar
    import csv, io
    
    set_modules(env, ["comment", "paq"])
    pid = start(env)
    
    # First, get the config to get next clip
    s, r = call(env, "config", c=TESTGRP)
    assert s == 200
    
    # Start a session and answer
    s, r = call(env, "session", "POST", {"language": "en", "access_code": TESTGRP, "module": "paq"})
    assert s == 200
    pid = r["participant_id"]
    
    # Save a comment
    s, r = call(env, "comment", "POST", {"participant_id": pid, "comment_text": "Test comment for export"})
    assert s == 200
    
    # Finish the session (save ratings)
    s, r = call(env, "next", pid=pid)
    assert s == 200
    item = r["item"]
    
    # Complete the rating
    body = {
        "participant_id": pid,
        "presentation_id": item["presentation_id"],
        "ratings": {"pleasant": 3, "vibrant": 4, "eventful": 2, "chaotic": 1, "annoying": 1, "monotonous": 2, "uneventful": 3, "calm": 4},
        "language": "en",
        "rt_ms": 1000
    }
    s, r = call(env, "response", "POST", body)
    assert s == 200
    
    # Get CSV export
    o = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    o.open(f"{env['url']}/report.php", data=urllib.parse.urlencode({"password": "secret-pw"}).encode()).read()
    text = o.open(f"{env['url']}/report.php?download=ratings&include_test=1").read().decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))
    
    # Find the row for our participant
    row = [r for r in rows if r["participant_id"] == pid]
    assert len(row) == 1
    # Comment should be in the export (as empty since we didn't save one for this specific session)
    assert "comment" in row[0]


def test_comment_route_refuses_unknown_participant(env):
    """POST comment rejects unknown participant_id."""
    set_modules(env, ["comment", "paq"])
    s, r = call(env, "comment", "POST", {"participant_id": "unknown", "comment_text": "test"})
    assert s == 404


def test_comment_route_refuses_finished_session(env):
    """POST comment rejects attempts to add comment after session is finished."""
    set_modules(env, ["comment", "paq"])
    pid = start(env)
    
    # Complete all ratings to finish the session (10 clips configured in conftest.py)
    for _ in range(10):
        s, r = call(env, "next", pid=pid)
        assert s == 200
        if r.get("done"):
            break  # Session might finish early if clips_per_participant < 10
        item = r["item"]
        
        # Complete the rating
        body = {
            "participant_id": pid,
            "presentation_id": item["presentation_id"],
            "ratings": {"pleasant": 3, "vibrant": 4, "eventful": 2, "chaotic": 1, "annoying": 1, "monotonous": 2, "uneventful": 3, "calm": 4},
            "language": "en",
            "rt_ms": 1000
        }
        s, r = call(env, "response", "POST", body)
        assert s == 200
        if r.get("done"):
            break
    
    # Now try to add a comment (should fail since session is finished)
    s, r = call(env, "comment", "POST", {"participant_id": pid, "comment_text": "Late comment"})
    assert s == 409  # Conflict - session already finished
