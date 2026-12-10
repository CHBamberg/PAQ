"""Browser test: the two Annex A.2 questions (resident or visitor, lay or expert) on the demographics page.

    pip install pytest playwright && playwright install chromium
    pytest tests/test_annex_a2_browser.py

A simulated participant answers the two radio questions in headless Chromium (English and German), goes on to the
volume page (the session is created there) and the test checks the stored values. By default (interface.annex_a2_required
= true) the page does not continue until both are answered. With the setting false they are optional: a participant who
skips them can still continue and the session stores NULL. The tests are skipped if Playwright or its browser is not
installed.
"""
from __future__ import annotations

import math
import sqlite3
import struct
import wave

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

CODE = "A2BR-CODE"
N_CLIPS = 2


def write_wav(path, seconds=2.0, freq=440.0, rate=8000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(3000 * math.sin(2 * math.pi * freq * i / rate))) for i in range(int(seconds * rate))))


def db(env, sql, *a):
    with sqlite3.connect(env["db"]) as c:
        return c.execute(sql, a).fetchall()


def set_setting(env, key, value_json):
    with sqlite3.connect(env["db"]) as c:
        c.execute("DELETE FROM settings WHERE skey = ?", (key,))
        c.execute("INSERT INTO settings (skey, svalue, updated_at) VALUES (?,?,?)", (key, value_json, "2026-01-01T00:00:00Z"))


@pytest.fixture(scope="module")
def site(env):
    audio = env["base"] / "public" / "audio"
    audio.mkdir(exist_ok=True)
    with sqlite3.connect(env["db"]) as c:
        c.execute("DELETE FROM clip_use"); c.execute("DELETE FROM clips")
        for i in range(1, N_CLIPS + 1):
            name = f"a2_{i:02d}.wav"
            write_wav(audio / name, freq=220 * i)
            c.execute("INSERT INTO clips (clip_id, filename) VALUES (?,?)", (i, name))
            c.execute("INSERT INTO clip_use (clip_id, module_id) VALUES (?, 'paq')", (i,))
    with open(env["priv"] / "access_codes.csv", "a", encoding="utf-8") as f:
        f.write("A2BRCODE,0,,annex a2 browser\n")
    set_setting(env, "device.block_mobile", "false")
    set_setting(env, "attention.enabled", "false")
    return env


@pytest.fixture(scope="module")
def pw():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        except Exception as e:                       # browser not installed
            pytest.skip(f"Chromium not available: {e}")
        yield p, b
        b.close()


def new_page(pw):
    p, b = pw
    ctx = b.new_context(viewport={"width": 1280, "height": 800})
    page = ctx.new_page()
    page.problems = []
    page.on("pageerror", lambda e: page.problems.append(f"page error: {e}"))
    page.on("console", lambda m: m.type == "error" and "favicon" not in m.text and page.problems.append(f"console: {m.text}"))
    page.on("response", lambda r: r.status >= 400 and "favicon" not in r.url and page.problems.append(f"HTTP {r.status}: {r.url}"))
    return ctx, page


@pytest.fixture(autouse=True)
def default_setting(site):
    """Each test starts with the default: the setting is not stored, so the two questions are required."""
    with sqlite3.connect(site["db"]) as c:
        c.execute("DELETE FROM settings WHERE skey = ?", ("interface.annex_a2_required",))


def to_volume_page(page, site, lang, answers=None, go=True):
    """Demographics, the listening situation, then the volume page. answers: name -> value, clicked on the
    demographics page in addition to the five standard questions. go=False: stop on the demographics page."""
    page.goto(f"{site['url']}/?c={CODE}&lang={lang}")
    page.wait_for_selector("#consent")
    page.check("#consent"); page.click("#go")
    page.wait_for_selector("input[name=age_group]")
    for name, val in [("age_group", "25-34"), ("gender", "na"), ("first_language", "en"), ("sound_expertise", "hobby"), ("residence", "city")]:
        page.check(f"input[name={name}][value='{val}']")
    for name, val in (answers or {}).items():
        page.check(f"input[name={name}][value='{val}']")
    if not go:
        return
    page.click("#go")
    page.wait_for_selector("input[name=device]")
    page.check("input[name=device][value=headphones]"); page.check("input[name=env][value=quiet]"); page.check("input[name=hear][value=no]"); page.check("input[name=visit_purpose][value=walk]")
    page.click("#go")
    page.wait_for_selector("#play")


def stored(site, pid):
    return db(site, "SELECT site_relation, participant_type FROM participants WHERE participant_id = ?", pid)[0]


def newest_participant(site):
    return db(site, "SELECT participant_id FROM participants ORDER BY started_at DESC, rowid DESC LIMIT 1")[0][0]


@pytest.mark.parametrize("lang", ["en", "de"])
def test_answers_are_stored(site, pw, lang):
    """Answering both questions stores the values of the chosen radios."""
    ctx, page = new_page(pw)
    try:
        to_volume_page(page, site, lang, {"site_relation": "visitor", "participant_type": "expert"})
        assert page.problems == []
    finally:
        ctx.close()
    assert stored(site, newest_participant(site)) == ("visitor", "expert")


def test_labels_are_translated(site, pw):
    """Both questions show three options with a text in the chosen language (no raw keys on the page)."""
    ctx, page = new_page(pw)
    try:
        page.goto(f"{site['url']}/?c={CODE}&lang=de")
        page.wait_for_selector("#consent")
        page.check("#consent"); page.click("#go")
        page.wait_for_selector("input[name=age_group]")
        for name in ["site_relation", "participant_type"]:
            assert page.locator(f"input[name={name}]").count() == 3
        body = page.inner_text("body")
        assert "demo_site_relation" not in body and "demo_participant_type" not in body
        assert all(t in body for t in ["Anwohner:in", "Besucher:in", "Laie", "Fachperson"])
    finally:
        ctx.close()


def test_required_by_default(site, pw):
    """With the setting at its default the page does not continue while either question is unanswered, shows the
    message, and continues once both are answered."""
    ctx, page = new_page(pw)
    try:
        to_volume_page(page, site, "en", go=False)
        page.click("#go")                                              # nothing of the two answered
        page.wait_for_selector("#msg", state="visible")
        assert "Please answer every question" in page.inner_text("#msg")
        assert page.locator("input[name=age_group]").first.is_visible() and page.locator("input[name=device]").count() == 0
        page.check("input[name=site_relation][value=resident]")
        page.click("#go")                                              # participant_type still missing
        page.wait_for_selector("#msg", state="visible")
        assert page.locator("input[name=device]").count() == 0
        page.check("input[name=participant_type][value=lay]")
        page.click("#go")
        page.wait_for_selector("input[name=device]")
        page.check("input[name=device][value=headphones]"); page.check("input[name=env][value=quiet]"); page.check("input[name=hear][value=no]"); page.check("input[name=visit_purpose][value=walk]")
        page.click("#go")
        page.wait_for_selector("#play")
        assert page.problems == []
    finally:
        ctx.close()
    assert stored(site, newest_participant(site)) == ("resident", "lay")


def test_na_is_a_valid_answer(site, pw):
    """'Prefer not to say' counts as answered when the questions are required."""
    ctx, page = new_page(pw)
    try:
        to_volume_page(page, site, "en", {"site_relation": "na", "participant_type": "na"})
    finally:
        ctx.close()
    assert stored(site, newest_participant(site)) == ("na", "na")


def test_optional_when_setting_is_false(site, pw):
    """With interface.annex_a2_required = false, skipping both questions does not block the page; NULL is stored."""
    set_setting(site, "interface.annex_a2_required", "false")
    ctx, page = new_page(pw)
    try:
        to_volume_page(page, site, "en")
        assert page.problems == []
    finally:
        ctx.close()
    assert stored(site, newest_participant(site)) == (None, None)


def test_one_answer_only_when_setting_is_false(site, pw):
    """Setting false, one of the two answered, the other skipped: only the answered one is stored."""
    set_setting(site, "interface.annex_a2_required", "false")
    ctx, page = new_page(pw)
    try:
        to_volume_page(page, site, "en", {"participant_type": "lay"})
    finally:
        ctx.close()
    assert stored(site, newest_participant(site)) == (None, "lay")
