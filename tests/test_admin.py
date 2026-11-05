"""Tests of the admin area (settings, modules, clips, terms, texts) against the PHP built-in server."""
from __future__ import annotations

import http.cookiejar
import io
import json
import re
import sqlite3
import struct
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave

import pytest

PASSWORD = "secret-pw"


class Browser:
    def __init__(self, base):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def get(self, path):
        with self.op.open(self.base + path) as r:
            return r.status, r.read().decode()

    def post(self, path, fields, files=None):
        if files:
            b = uuid.uuid4().hex
            body = b""
            for k, v in fields:
                body += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
            for k, name, data in files:
                body += (f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{name}"\r\n'
                         f'Content-Type: audio/wav\r\n\r\n').encode() + data + b"\r\n"
            body += f"--{b}--\r\n".encode()
            ct = f"multipart/form-data; boundary={b}"
        else:
            body = urllib.parse.urlencode(fields).encode()
            ct = "application/x-www-form-urlencoded"
        req = urllib.request.Request(self.base + path, data=body, headers={"Content-Type": ct})
        with self.op.open(req) as r:                      # redirects are followed (303 -> GET)
            return r.status, r.read().decode()


def csrf(html):
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)


@pytest.fixture(scope="module")
def adm(env):
    b = Browser(env["url"])
    s, html = b.post("/admin.php", [("password", PASSWORD)])
    assert "Soundscape survey" in html
    return b


def api(env, route, **q):
    with urllib.request.urlopen(f"{env['url']}/api.php?r={route}&" + urllib.parse.urlencode(q)) as r:
        return json.loads(r.read())


def act(adm, tab, action, fields, **kw):
    _, html = adm.get(f"/admin.php?tab={tab}")
    return adm.post("/admin.php", [("csrf", csrf(html)), ("action", action)] + fields, **kw)[1]


def db(env, sql, *a):
    with sqlite3.connect(env["db"]) as c:
        return c.execute(sql, a).fetchall()


def test_login_required(env):
    b = Browser(env["url"])
    s, html = b.get("/admin.php")
    assert "Admin password" in html
    s, html = b.post("/admin.php", [("password", "wrong")])
    assert "Wrong password" in html


def test_csrf_required(env, adm):
    _, html = adm.get("/admin.php?tab=modules")
    _, out = adm.post("/admin.php", [("csrf", "bad"), ("action", "save_modules")])
    assert "expired" in out
    assert api(env, "config")["module_enabled"] is True


def test_settings_roundtrip_and_validation(env, adm):
    base = [("study__languages[]", "de"), ("study__languages[]", "en"), ("study__default_language", "de"),
            ("access__require_code", "1")]
    out = act(adm, "settings", "save_settings", base + [("stimuli__clip_duration_s", "7")])
    assert "Settings saved" in out
    assert api(env, "config")["clip_duration_s"] == 7
    out = act(adm, "settings", "save_settings", base + [("stimuli__clip_duration_s", "abc")])
    assert "Nothing saved" in out
    assert api(env, "config")["clip_duration_s"] == 7                # unchanged
    # a value equal to config.ini is not stored as an override
    out = act(adm, "settings", "save_settings", base + [("stimuli__clip_duration_s", "2")])
    assert db(env, "SELECT COUNT(*) FROM settings WHERE skey='stimuli.clip_duration_s'") == [(0,)]
    # invalid combination: default language not offered
    out = act(adm, "settings", "save_settings", [("study__languages[]", "en"), ("study__default_language", "de")])
    assert "Nothing saved" in out


def test_terms_and_texts(env, adm):
    terms = []
    for k in ["pleasant", "vibrant", "eventful", "chaotic", "annoying", "monotonous", "uneventful", "calm"]:
        for l in ("de", "en"):
            terms.append((f"term__{k}__{l}", "angenehm" if (k, l) == ("pleasant", "de") else k))
    out = act(adm, "terms", "save_terms", terms)
    assert "terms saved" in out
    cfg = api(env, "config")
    it = next(i for i in cfg["items"] if i["key"] == "pleasant")
    assert it["terms"]["de"] == "angenehm"
    defaults = json.load(open(env["base"] / "public/static/texts.json", encoding="utf-8"))
    fields = [("lang", "en")] + [(f"t__{k}", v) for k, v in defaults["en"].items()]
    fields = [(k, "Custom start" if k == "t__start" else v) for k, v in fields]
    out = act(adm, "texts", "save_texts", fields)
    assert "saved for en" in out
    assert api(env, "config")["texts"]["en"]["start"] == "Custom start"
    # placeholder must stay
    ph = next(k for k, v in defaults["en"].items() if "{" in v)
    fields2 = [("lang", "en")] + [(f"t__{k}", ("no placeholder" if k == ph else v)) for k, v in defaults["en"].items()]
    assert "placeholder" in act(adm, "texts", "save_texts", fields2)
    # resetting to the default removes the override
    act(adm, "texts", "save_texts", [("lang", "en")] + [(f"t__{k}", v) for k, v in defaults["en"].items()])
    assert not api(env, "config")["texts"]


def wav_bytes(seconds=1):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
        w.writeframes(struct.pack("<h", 0) * 8000 * seconds)
    return buf.getvalue()


def test_clip_list_and_use_flag(env, adm):
    audio = env["base"] / "public/audio"
    audio.mkdir(exist_ok=True)
    (audio / "extra.wav").write_bytes(wav_bytes())                    # file copied by hand, not registered
    _, html = adm.get("/admin.php?tab=clips")
    assert 'value="extra.wav"' in html and 'value="clip_01.flac"' not in html     # only existing files are listed
    assert 'name="use[paq][]"' in html and 'name="use[rgt][]"' in html           # one column per module
    assert re.search(r'name="use\[rgt\]\[\]"[^>]*disabled', html)               # RGT is not available yet
    out = act(adm, "clips", "clip_upload", [], files=[("audio[]", "new clip.wav", wav_bytes())])
    assert "new_clip.wav added (used by paq)" in out
    assert db(env, "SELECT module_id FROM clip_use u JOIN clips c ON c.clip_id=u.clip_id WHERE c.filename='new_clip.wav'") == [("paq",)]
    assert "not a WAV" in act(adm, "clips", "clip_upload", [], files=[("audio[]", "x.wav", b"not audio at all")])
    # tick extra.wav for paq, untick new_clip.wav
    out = act(adm, "clips", "clip_save", [("use[paq][]", "extra.wav"), ("label[extra.wav]", "my label")])
    assert "Saved" in out
    assert db(env, "SELECT c.label FROM clip_use u JOIN clips c ON c.clip_id=u.clip_id WHERE c.filename='extra.wav' AND u.module_id='paq'") == [("my label",)]
    assert db(env, "SELECT COUNT(*) FROM clip_use u JOIN clips c ON c.clip_id=u.clip_id WHERE c.filename='new_clip.wav'") == [(0,)]
    # nothing ticked: sessions cannot start
    act(adm, "clips", "clip_save", [])
    body = json.dumps({"language": "en", "access_code": "LIMT-CODE", "listening_device": "headphones", "listening_environment": "quiet",
                       "age_group": "25-34", "gender": "na", "first_language": "other", "first_language_other": "Italian",
                       "sound_expertise": "hobby", "residence": "city"}).encode()
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(urllib.request.Request(env["url"] + "/api.php?r=session", data=body, headers={"Content-Type": "application/json"}))
    assert e.value.code == 503
    act(adm, "clips", "clip_save", [("use[paq][]", "extra.wav"), ("use[paq][]", "new_clip.wav")])
    assert db(env, "SELECT COUNT(*) FROM clip_use WHERE module_id='paq'")[0][0] == 2


def test_module_off(env, adm):
    out = act(adm, "modules", "save_modules", [])
    assert "off now" in out
    assert api(env, "config")["module_enabled"] is False
    with pytest.raises(urllib.error.HTTPError) as e:
        api(env, "state", pid="x")
    assert e.value.code == 503
    out = act(adm, "modules", "save_modules", [("modules[]", "paq"), ("modules[]", "rgt")])
    assert "paq" in out and "rgt" not in out.split("Modules saved:")[1].split(".")[0]
    assert api(env, "config")["module_enabled"] is True


def test_report_is_a_tab(env, adm):
    _, html = adm.get("/admin.php?tab=report")
    assert 'src="report.php?embed=1"' in html and 'href="admin.php?tab=clips"' in html
    _, rep = adm.get("/report.php?embed=1")
    assert 'name="embed" value="1"' in rep and 'href="admin.php"' not in rep
    _, plain = adm.get("/report.php")
    assert 'href="admin.php"' in plain


def test_session_starts_with_used_clip(env, adm):
    # the previous test left two clips in use
    body = json.dumps({"language": "en", "access_code": "LIMT-CODE", "listening_device": "headphones", "listening_environment": "quiet",
                       "age_group": "25-34", "gender": "na", "first_language": "other", "first_language_other": "Italian",
                       "sound_expertise": "hobby", "residence": "city"}).encode()
    r = urllib.request.urlopen(urllib.request.Request(env["url"] + "/api.php?r=session", data=body, headers={"Content-Type": "application/json"}))
    d = json.loads(r.read())
    assert d["volume_url"] in ("audio/extra.wav", "audio/new_clip.wav")


def codes_csv(env):
    import csv
    return list(csv.DictReader(open(env["priv"] / "access_codes.csv", encoding="utf-8")))


def group_post(adm, fields):
    _, html = adm.get("/report.php")
    return adm.post("/report.php", [("csrf", csrf(html))] + fields)[1]


def test_group_add_edit_delete(env, adm):
    out = group_post(adm, [("action", "add_group"), ("name", "Pilot run"), ("max", "5"), ("until", ""), ("test", "1")])
    assert "test group" in out
    row = next(r for r in codes_csv(env) if r["note"] == "Pilot run")
    assert row["test"] == "1" and row["max_uses"] == "5"
    assert set(codes_csv(env)[0]) == {"code", "max_uses", "valid_until", "note", "test"}      # old file upgraded to five columns
    _, page = adm.get("/report.php")
    assert '"test":true' in page.replace(" ", "")
    # edit: rename, no longer a test group, new maximum
    out = group_post(adm, [("action", "edit_group"), ("code", row["code"]), ("name", "Pilot 2"), ("max", "9"), ("until", "2030-01-31")])
    assert "saved" in out
    row2 = next(r for r in codes_csv(env) if r["code"] == row["code"])
    assert (row2["note"], row2["max_uses"], row2["valid_until"], row2["test"]) == ("Pilot 2", "9", "2030-01-31", "0")
    bad = group_post(adm, [("action", "edit_group"), ("code", row["code"]), ("name", ""), ("max", "9"), ("until", "")])
    assert "Not done" in bad
    # a group with sessions cannot be deleted
    out = group_post(adm, [("action", "delete_group"), ("code", "LIMTCODE")])
    assert "Not done" in out and any(r["code"] == "LIMTCODE" for r in codes_csv(env))
    out = group_post(adm, [("action", "delete_group"), ("code", row["code"])])
    assert "deleted" in out and not any(r["code"] == row["code"] for r in codes_csv(env))
    # legacy: a group named "test" in a file without the column still counts as a test group
    assert next(r for r in codes_csv(env) if r["note"] == "test")["test"] == "1"
