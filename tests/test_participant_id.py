"""Optional participant identifier (interface.participant_id): off = anonymous, ask = typed, url = from the link."""
from __future__ import annotations

import re
import json
import sqlite3
import urllib.error
import urllib.parse
import urllib.request

import pytest

from test_admin import Browser, PASSWORD

GROUP = "TSTG-CODE"          # test group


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


def setting(env, key, value):
    sql(env, "DELETE FROM settings WHERE skey = ?", key)
    if value is not None:
        sql(env, "INSERT INTO settings (skey, svalue, updated_at) VALUES (?,?,'x')", key, json.dumps(value))


@pytest.fixture(scope="module", autouse=True)
def clips(env):
    sql(env, "DELETE FROM clip_use")
    for i in range(1, 6):
        sql(env, "INSERT INTO clip_use (clip_id, module_id) VALUES (?, 'paq')", i)
        sql(env, "INSERT INTO clip_use (clip_id, module_id) VALUES (?, 'rgt')", i)
    setting(env, "modules.enabled", ["paq"])
    yield
    setting(env, "interface.participant_id", None)
    setting(env, "modules.enabled", ["paq"])


@pytest.fixture(autouse=True)
def reset_mode(env):
    setting(env, "interface.participant_id", None)
    setting(env, "interface.participant_id_param", None)
    yield


def session(env, module="paq", **extra):
    return call(env, "session", "POST", {"language": "en", "access_code": GROUP, "module": module, "listening_device": "headphones",
                                         "listening_environment": "quiet", "age_group": "25-34", "gender": "na", "first_language": "en",
                                         "sound_expertise": "hobby", "residence": "city", **extra})


def stored(env, pid, table="participants"):
    return sql(env, f"SELECT external_id FROM {table} WHERE participant_id = ?", pid)[0][0]


def test_default_is_anonymous_and_ignores_what_a_browser_sends(env):
    s, r = call(env, "config", c=GROUP)
    assert r["interface"]["participant_id"] == "off"
    s, r = session(env, external_id="SNEAKY1")
    assert s == 200
    assert stored(env, r["participant_id"]) is None


def test_public_config_tells_the_page_the_mode_and_the_parameter(env):
    setting(env, "interface.participant_id", "url")
    setting(env, "interface.participant_id_param", "PROLIFIC_PID")
    s, r = call(env, "config", c=GROUP)
    assert (r["interface"]["participant_id"], r["interface"]["participant_id_param"]) == ("url", "PROLIFIC_PID")


@pytest.mark.parametrize("mode", ["ask", "url"])
def test_identifier_is_required_validated_and_stored(env, mode):
    setting(env, "interface.participant_id", mode)
    s, r = session(env)
    assert (s, r["detail"]) == (400, "participant_id_required")
    s, r = session(env, external_id="   ")
    assert (s, r["detail"]) == (400, "participant_id_required")
    for bad in ["a b", "x" * 41, "name@example.org", "Müller", "a;b", "=1+1 ", "ID\n2", "'", "a/b"]:
        s, r = session(env, external_id=bad)
        assert (s, r["detail"]) == (400, "participant_id_invalid"), bad
    s, r = session(env, external_id="  AB-12_c.d  ")
    assert s == 200, r
    assert stored(env, r["participant_id"]) == "AB-12_c.d"
    s, r = session(env, external_id="x" * 40)
    assert s == 200


def test_rejected_attempts_create_no_session(env):
    setting(env, "interface.participant_id", "ask")
    before = sql(env, "SELECT COUNT(*) FROM participants")[0][0]
    for bad in ["", "a b", "x" * 41]:
        session(env, external_id=bad)
    assert sql(env, "SELECT COUNT(*) FROM participants")[0][0] == before


def test_a_later_module_takes_the_identifier_from_the_first_session(env):
    setting(env, "interface.participant_id", "ask")
    setting(env, "modules.enabled", ["paq", "rgt"])
    s, r = session(env, external_id="FIRST1")
    assert s == 200, r
    pid = r["participant_id"]
    sql(env, "UPDATE participants SET finished_at = '2026-01-01T00:00:00Z', stop_reason = 'completed' WHERE participant_id = ?", pid)
    s, r2 = session(env, module="rgt", person_id=pid, external_id="OTHER9")      # a different id is ignored: it is one person
    assert s == 200, r2
    assert stored(env, r2["participant_id"], "rgt_participants") == "FIRST1"
    assert sql(env, "SELECT person_id FROM rgt_participants WHERE participant_id = ?", r2["participant_id"])[0][0] == pid


def test_rgt_only_link_stores_the_identifier(env):
    setting(env, "interface.participant_id", "ask")
    setting(env, "modules.enabled", ["rgt"])
    s, r = session(env, module="rgt")
    assert (s, r["detail"]) == (400, "participant_id_required")
    s, r = session(env, module="rgt", external_id="RGT-7")
    assert s == 200, r
    assert stored(env, r["participant_id"], "rgt_participants") == "RGT-7"


def test_identifier_is_in_the_csv_exports(env):
    setting(env, "interface.participant_id", "ask")
    setting(env, "modules.enabled", ["paq"])
    s, r = session(env, external_id="CSV-ID-1")
    assert s == 200
    adm = Browser(env["url"])
    adm.post("/admin.php", [("password", PASSWORD)])
    for what in ("participants", "ratings"):
        status, body = adm.get(f"/report.php?download={what}&include_test=1&include_unfinished=1")
        header = body.splitlines()[0].split(",")
        assert status == 200 and "external_id" in header, (what, header)
    status, body = adm.get("/report.php?download=participants&include_test=1&include_unfinished=1")
    lines = body.splitlines()
    col = lines[0].split(",").index("external_id")
    assert any(line.split(",")[col] == "CSV-ID-1" for line in lines[1:])


def test_switching_back_to_off_keeps_old_ids_but_stores_no_new_ones(env):
    setting(env, "interface.participant_id", "ask")
    s, r = session(env, external_id="OLD-ONE")
    old = r["participant_id"]
    setting(env, "interface.participant_id", "off")
    s, r = session(env, external_id="NEW-ONE")
    assert stored(env, old) == "OLD-ONE" and stored(env, r["participant_id"]) is None


def test_report_pages_show_an_id_column_only_when_ids_exist(env):
    adm = Browser(env["url"])
    adm.post("/admin.php", [("password", PASSWORD)])
    sql(env, "DELETE FROM presentations"); sql(env, "DELETE FROM participants"); sql(env, "DELETE FROM rgt_participants")
    setting(env, "modules.enabled", ["paq", "rgt"])
    s, r = session(env)                                            # anonymous
    q = "include_test=1&include_unfinished=1"
    _, html = adm.get(f"/report.php?{q}")
    assert '"external_id":null' in html.replace(" ", "") and "HAS_ID" in html
    setting(env, "interface.participant_id", "ask")
    s, r = session(env, external_id="SHOW-ME-1")
    _, html = adm.get(f"/report.php?{q}")
    assert "SHOW-ME-1" in html
    s, r = session(env, module="rgt", external_id="RGT-SHOW-2")
    _, html = adm.get(f"/report.php?module=rgt&{q}")
    ids = [x["external_id"] for x in json.loads(re.search(r'id="report-data">(.*?)</script>', html, re.S).group(1))["people"]]
    assert "RGT-SHOW-2" in ids
    setting(env, "interface.participant_id", None)
    sql(env, "DELETE FROM rgt_participants")
    s, r = session(env, module="rgt")
    _, html = adm.get(f"/report.php?module=rgt&{q}")
    ids = [x["external_id"] for x in json.loads(re.search(r'id="report-data">(.*?)</script>', html, re.S).group(1))["people"]]
    assert ids and not any(ids)                                    # anonymous study: no ID, so the page draws no ID column
