"""Browser test: direct circumplex (x/y) response format end-to-end in Playwright."""
from __future__ import annotations

import math
import sqlite3
import struct
import wave

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

CODE = "CIRCBR-CODE"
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
            name = f"circ_{i:02d}.wav"
            write_wav(audio / name, freq=220 * i)
            c.execute("INSERT INTO clips (clip_id, filename) VALUES (?,?)", (i, name))
            c.execute("INSERT INTO clip_use (clip_id, module_id) VALUES (?, 'paq')", (i,))
    with open(env["priv"] / "access_codes.csv", "a", encoding="utf-8") as f:
        f.write("CIRCBRCODE,0,,circumplex browser\n")
    set_setting(env, "device.block_mobile", "false")
    set_setting(env, "attention.enabled", "false")
    set_setting(env, "paq.response_format", '"circumplex"')
    return env


@pytest.fixture(scope="module")
def pw():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        except Exception as e:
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


def test_full_survey_in_circumplex_mode(site, pw):
    """Run a full short survey in circumplex mode: table absent, submit disabled before click, click & keyboard work, stored in DB."""
    ctx, page = new_page(pw)
    try:
        page.goto(f"{site['url']}/?c={CODE}&lang=en")
        page.wait_for_selector("#consent")
        page.check("#consent"); page.click("#go")

        page.wait_for_selector("input[name=age_group]")
        for name, val in [("age_group", "25-34"), ("gender", "na"), ("first_language", "en"),
                          ("sound_expertise", "hobby"), ("residence", "city"),
                          ("site_relation", "resident"), ("participant_type", "lay")]:
            page.check(f"input[name={name}][value='{val}']")
        page.click("#go")

        page.wait_for_selector("input[name=device]")
        page.check("input[name=device][value=headphones]")
        page.check("input[name=env][value=quiet]")
        page.check("input[name=hear][value=no]")
        page.click("#go")

        page.wait_for_selector("#play")
        page.click("#play")
        page.wait_for_function("!document.getElementById('go').disabled", timeout=15000)
        page.click("#go")

        page.wait_for_selector("ol.muted")
        page.click("#go")

        # Clip 1: place point by clicking upper-right quadrant (pleasant > 0, eventful > 0)
        page.wait_for_selector("#paq-circumplex")
        assert page.locator("table#paq").count() == 0
        assert page.locator("#submit").is_disabled()

        page.click("#play")
        page.wait_for_selector("#circumplex-wrap:not(.locked)", timeout=15000)
        assert page.locator("#submit").is_disabled()  # still disabled until a point is placed

        box = page.locator("#paq-circumplex").bounding_box()
        page.mouse.click(box["x"] + box["width"] * 0.65, box["y"] + box["height"] * 0.35)
        assert not page.locator("#submit").is_disabled()
        page.click("#submit")

        # Clip 2: place point using keyboard arrows
        page.wait_for_selector("#paq-circumplex")
        page.click("#play")
        page.wait_for_selector("#circumplex-wrap:not(.locked)", timeout=15000)
        page.focus("#paq-circumplex")
        page.keyboard.press("ArrowLeft")
        page.keyboard.press("ArrowDown")
        assert not page.locator("#submit").is_disabled()
        page.click("#submit")

        page.wait_for_selector("h1")
        page.wait_for_function("document.querySelector('h1') && /thank/i.test(document.querySelector('h1').textContent)", timeout=10000)

        rows = db(site, "SELECT response_format, iso_pleasant, iso_eventful, pleasant FROM ratings ORDER BY rating_id DESC LIMIT 2")
        assert len(rows) == 2
        for fmt, iso_p, iso_e, pleasant in rows:
            assert fmt == "circumplex"
            assert -1.0 <= iso_p <= 1.0 and -1.0 <= iso_e <= 1.0
            assert pleasant is None
        assert page.problems == []
    finally:
        ctx.close()
