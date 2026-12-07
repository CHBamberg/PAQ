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
    for f in (env["base"] / "public/audio").glob("clip_*.flac"):      # the admin tests start from an empty audio folder
        f.unlink()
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
    base = [("study__languages[]", "de"), ("study__languages[]", "en"), ("study__languages[]", "it"),
            ("study__default_language", "de"), ("access__require_code", "1")]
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
        for l in ("de", "en", "it"):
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
    assert not re.search(r'name="use\[rgt\]\[\]"[^>]*disabled', html)           # RGT is available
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
    assert "Modules saved: paq, rgt" in out
    assert api(env, "config")["module"] == "paq"              # a link runs one module: the first enabled one
    assert api(env, "config")["module_enabled"] is True


def test_module_order_and_interview(env, adm):
    out = act(adm, "modules", "save_modules", [("modules[]", "paq"), ("modules[]", "rgt"), ("order[paq]", "2"), ("order[rgt]", "1")])
    assert "Modules saved: rgt, paq" in out
    out = act(adm, "modules", "save_modules", [("modules[]", "interview")])
    assert "tick the PAQ module" in out
    out = act(adm, "modules", "save_modules", [("modules[]", "paq"), ("modules[]", "interview"), ("order[paq]", "2"), ("order[interview]", "1")])
    assert "Modules saved: interview, paq" in out
    assert api(env, "config")["module"] == "paq"
    act(adm, "modules", "save_modules", [("modules[]", "paq"), ("modules[]", "rgt")])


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


def test_clip_with_missing_file_is_not_offered(env, adm):
    import sqlite3
    c = sqlite3.connect(env["db"])
    c.execute("INSERT INTO clips (clip_id, filename, label) VALUES (500, 'gone.wav', 'gone')")
    c.execute("INSERT INTO clip_use (clip_id, module_id) VALUES (500, 'paq')")
    c.commit(); c.close()
    body = json.dumps({"language": "en", "access_code": "TSTG-CODE", "listening_device": "headphones", "listening_environment": "quiet",
                       "age_group": "25-34", "gender": "na", "first_language": "other", "first_language_other": "Italian",
                       "sound_expertise": "hobby", "residence": "city"}).encode()
    for _ in range(4):
        d = json.loads(urllib.request.urlopen(urllib.request.Request(env["url"] + "/api.php?r=session", data=body, headers={"Content-Type": "application/json"})).read())
        assert d["volume_url"] != "audio/gone.wav"
        assert db(env, "SELECT COUNT(*) FROM presentations p JOIN clips c ON c.clip_id=p.clip_id WHERE p.participant_id=? AND c.filename='gone.wav'", d["participant_id"]) == [(0,)]


def codes_csv(env):
    import csv
    return list(csv.DictReader(open(env["priv"] / "access_codes.csv", encoding="utf-8")))


def group_post(adm, fields):
    _, html = adm.get("/admin.php?tab=groups")
    return adm.post("/admin.php?tab=groups", [("csrf", csrf(html))] + fields)[1]


def test_group_add_edit_delete(env, adm):
    out = group_post(adm, [("action", "add_group"), ("name", "Pilot run"), ("max", "5"), ("until", ""), ("test", "1")])
    assert "test group" in out
    # the link uses the address the admin is visiting, not the (here deliberately wrong) site_url of the config
    assert f"link {env['url']}/?c=" in out and "example.test" not in out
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
    # ... unless explicitly deleted together with its sessions (needs the confirmation box); other groups keep their data
    n_other = db(env, "SELECT COUNT(*) FROM participants WHERE access_code <> 'LIMTCODE'")[0][0]
    n_lim = db(env, "SELECT COUNT(*) FROM participants WHERE access_code = 'LIMTCODE'")[0][0]
    assert n_lim > 0
    out = group_post(adm, [("action", "delete_group"), ("code", "LIMTCODE"), ("with_sessions", "1")])
    assert "Not done" in out and db(env, "SELECT COUNT(*) FROM participants WHERE access_code = 'LIMTCODE'")[0][0] == n_lim
    out = group_post(adm, [("action", "delete_group"), ("code", "LIMTCODE"), ("with_sessions", "1"), ("understood", "1")])
    assert "its sessions deleted" in out and not any(r["code"] == "LIMTCODE" for r in codes_csv(env))
    assert db(env, "SELECT COUNT(*) FROM participants WHERE access_code = 'LIMTCODE'") == [(0,)]
    assert db(env, "SELECT COUNT(*) FROM participants WHERE access_code <> 'LIMTCODE'")[0][0] == n_other
    assert db(env, "SELECT COUNT(*) FROM presentations p LEFT JOIN participants q ON q.participant_id=p.participant_id WHERE q.participant_id IS NULL") == [(0,)]
    out = group_post(adm, [("action", "delete_group"), ("code", row["code"])])
    assert "deleted" in out and not any(r["code"] == row["code"] for r in codes_csv(env))
    # legacy: a group named "test" in a file without the column still counts as a test group
    assert next(r for r in codes_csv(env) if r["note"] == "test")["test"] == "1"


# ------------------------------------------------------------------ groups with their own configuration

from html.parser import HTMLParser


class FormFields(HTMLParser):
    """Fields a browser would send for the form that contains <input name=action value=ACTION>."""
    def __init__(self, action):
        super().__init__()
        self.action, self.forms, self.cur, self.sel, self.opt = action, [], None, None, None

    def handle_starttag(self, tag, a):
        a = dict(a)
        if tag == "form":
            self.cur = []
        elif self.cur is not None and tag == "input" and a.get("name"):
            t = a.get("type", "text")
            if t in ("checkbox", "radio") and "checked" not in a:
                return
            self.cur.append((a["name"], a.get("value", "on" if t == "checkbox" else "")))
        elif self.cur is not None and tag == "select":
            self.sel = {"name": a.get("name"), "chosen": None, "first": None}
        elif self.cur is not None and tag == "option" and self.sel is not None:
            self.opt = {"value": a.get("value"), "text": "", "selected": "selected" in a}

    def handle_data(self, data):
        if self.opt is not None:
            self.opt["text"] += data

    def handle_endtag(self, tag):
        if tag == "option" and self.opt is not None and self.sel is not None:
            v = self.opt["value"] if self.opt["value"] is not None else self.opt["text"]
            if self.sel["first"] is None:
                self.sel["first"] = v
            if self.opt["selected"]:
                self.sel["chosen"] = v
            self.opt = None
        if tag == "select" and self.sel is not None:
            self.cur.append((self.sel["name"], self.sel["chosen"] if self.sel["chosen"] is not None else self.sel["first"]))
            self.sel = None
        if tag == "form" and self.cur is not None:
            self.forms.append(self.cur)
            self.cur = None

    def fields(self):
        for f in self.forms:
            if ("action", self.action) in f:
                return f
        raise AssertionError(f"no form {self.action}")


def page_fields(adm, url, action):
    _, html = adm.get(url)
    p = FormFields(action)
    p.feed(html)
    return p.fields()


def config_for(env, code=None):
    return api(env, "config", **({"c": code} if code else {}))


def new_group(adm, env, name):
    group_post(adm, [("action", "add_group"), ("name", name), ("max", "0"), ("until", "")])
    return next(r["code"] for r in codes_csv(env) if r["note"] == name)


def start_session(env, code):
    body = json.dumps({"language": "en", "access_code": code, "listening_device": "headphones", "listening_environment": "quiet",
                       "age_group": "25-34", "gender": "na", "first_language": "other", "first_language_other": "Italian",
                       "sound_expertise": "hobby", "residence": "city"}).encode()
    req = urllib.request.Request(env["url"] + "/api.php?r=session", data=body, headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req).read())


def test_group_settings_clips_texts_modules(env, adm):
    # recordings for the study: two files
    audio = env["base"] / "public/audio"
    audio.mkdir(exist_ok=True)
    for n in ("g1.wav", "g2.wav", "g3.wav", "g4.wav"):
        (audio / n).write_bytes(wav_bytes())
    act(adm, "clips", "clip_save", [("use[paq][]", n) for n in ("g1.wav", "g2.wav", "g3.wav", "g4.wav")])
    alpha, beta = new_group(adm, env, "Alpha"), new_group(adm, env, "Beta")
    url = f"/admin.php?tab=groups&code={alpha}"

    # the group list and a group page open
    _, html = adm.get("/admin.php?tab=groups")
    assert "Alpha" in html and "Beta" in html
    assert re.search(rf'<a href="[^"]*\?c={alpha}" target="_blank" rel="noopener"', html)       # invitation links open a new tab
    _, page = adm.get(f"/admin.php?tab=groups&code={alpha}")
    assert re.search(rf'<a href="[^"]*\?c={alpha}" target="_blank" rel="noopener"', page)
    # settings: a different clip length for Alpha only
    f = [(k, "9" if k == "stimuli__clip_duration_s" else v) for k, v in page_fields(adm, url + "&part=settings", "group_settings")]
    _, html = adm.post("/admin.php", [("csrf", csrf(adm.get(url)[1]))] + [x for x in f if x[0] != "csrf"])
    assert "Group settings saved (1 differ" in html
    assert config_for(env, alpha)["clip_duration_s"] == 9
    assert config_for(env, beta)["clip_duration_s"] == 2 and config_for(env)["clip_duration_s"] == 2
    assert db(env, "SELECT COUNT(*) FROM group_settings WHERE gcode=?", alpha) == [(1,)]
    # texts: own start button text for Alpha
    defaults = json.load(open(env["base"] / "public/static/texts.json", encoding="utf-8"))
    fields = [("code", alpha), ("lang", "en")] + [(f"t__{k}", "Alpha start" if k == "start" else v) for k, v in defaults["en"].items()]
    assert "saved for en" in act(adm, f"groups&code={alpha}", "group_texts", fields)
    assert config_for(env, alpha)["texts"]["en"]["start"] == "Alpha start"
    assert not config_for(env, beta)["texts"] and not config_for(env)["texts"]
    # the count next to "same recordings as the whole study" ignores registered clips whose audio file is missing
    c = sqlite3.connect(env["db"]); c.execute("INSERT OR IGNORE INTO clips (clip_id, filename) VALUES (500, 'gone.wav')")
    c.execute("INSERT OR IGNORE INTO clip_use (clip_id, module_id) VALUES (500, 'paq')"); c.commit(); c.close()
    used = [r[0] for r in db(env, "SELECT c.filename FROM clip_use u JOIN clips c ON c.clip_id=u.clip_id WHERE u.module_id='paq'")]
    _, html = adm.get(url + "&part=clips")
    present = [f for f in used if (audio / f).exists()]
    assert "gone.wav" in used and len(present) == len(used) - 1
    assert f"same recordings as the whole study ({len(present)})" in html
    # recordings: Alpha gets its own two files, Beta follows the study (four files)
    out = act(adm, f"groups&code={alpha}", "group_clips", [("code", alpha), ("cmode[paq]", "own"), ("gclip[paq][]", "g1.wav"), ("gclip[paq][]", "g2.wav")])
    assert "saved" in out
    s = start_session(env, alpha)
    names = {r[0] for r in db(env, "SELECT c.filename FROM presentations p JOIN clips c ON c.clip_id=p.clip_id WHERE p.participant_id=?", s["participant_id"])}
    assert names == {"g1.wav", "g2.wav"} and s["volume_url"] in ("audio/g1.wav", "audio/g2.wav")
    s = start_session(env, beta)
    names = {r[0] for r in db(env, "SELECT c.filename FROM presentations p JOIN clips c ON c.clip_id=p.clip_id WHERE p.participant_id=?", s["participant_id"])}
    assert names >= {"g3.wav", "g4.wav"}
    assert "choose at least one" in act(adm, f"groups&code={alpha}", "group_clips", [("code", alpha), ("cmode[paq]", "own")])
    # modules: none is refused; a group without any usable module is served nothing
    assert "at least one module" in act(adm, f"groups&code={alpha}", "group_modules", [("code", alpha), ("mode", "own")])
    db_exec = sqlite3.connect(env["db"])
    db_exec.execute("INSERT INTO group_settings (gcode, skey, svalue, updated_at) VALUES (?, 'modules.enabled', '[]', 'x')", (beta,))
    db_exec.commit(); db_exec.close()
    assert config_for(env, beta)["module_enabled"] is False and config_for(env, alpha)["module_enabled"] is True
    with pytest.raises(urllib.error.HTTPError) as e:
        start_session(env, beta)
    assert e.value.code == 503
    act(adm, f"groups&code={beta}", "group_modules", [("code", beta), ("mode", "study")])
    assert config_for(env, beta)["module_enabled"] is True
    # deleting a group without sessions removes its configuration
    gamma = new_group(adm, env, "Gamma")
    act(adm, f"groups&code={gamma}", "group_clips", [("code", gamma), ("cmode[paq]", "own"), ("gclip[paq][]", "g3.wav")])
    assert db(env, "SELECT COUNT(*) FROM group_clips WHERE gcode=?", gamma) == [(1,)]
    group_post(adm, [("action", "delete_group"), ("code", gamma)])
    assert db(env, "SELECT COUNT(*) FROM group_clips WHERE gcode=?", gamma) == [(0,)]


def test_settings_save_keeps_settings_of_switched_off_modules(env, adm):
    # the PAQ module is off: saving the study-wide settings must not touch its settings
    before = db(env, "SELECT COUNT(*) FROM settings WHERE skey LIKE 'stimuli.%' OR skey LIKE 'paq.%'")[0][0]
    act(adm, "modules", "save_modules", [])
    f = [x for x in page_fields(adm, "/admin.php?tab=settings", "save_settings") if x[0] != "csrf"]
    adm.post("/admin.php", [("csrf", csrf(adm.get("/admin.php?tab=settings")[1]))] + f)
    act(adm, "modules", "save_modules", [("modules[]", "paq")])
    assert db(env, "SELECT COUNT(*) FROM settings WHERE skey LIKE 'stimuli.%' OR skey LIKE 'paq.%'")[0][0] == before
