"""Browser test: direct circumplex (x/y) response format end-to-end in Playwright."""
from __future__ import annotations

import math
import sqlite3
import struct
import wave

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

CODE = "CIRCBR-CODE"
GROUP_CODE = "CIRCGRP-CODE"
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


def reset_setting(env, key):
    with sqlite3.connect(env["db"]) as c:
        c.execute("DELETE FROM settings WHERE skey = ?", (key,))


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
            c.execute("INSERT INTO clip_use (clip_id, module_id) VALUES (?, 'rgt')", (i,))
        write_wav(audio / "circ_03.wav", freq=660)
        c.execute("INSERT INTO clips (clip_id, filename) VALUES (3, 'circ_03.wav')")
        c.execute("INSERT INTO clip_use (clip_id, module_id) VALUES (3, 'rgt')")
    with open(env["priv"] / "access_codes.csv", "a", encoding="utf-8") as f:
        f.write("CIRCBRCODE,0,,circumplex browser\n")
        f.write("CIRCGRPCODE,0,,circumplex group\n")
    set_setting(env, "device.block_mobile", "false")
    set_setting(env, "attention.enabled", "false")
    set_setting(env, "rgt.similarity_backend", '"text"')
    set_setting(env, "paq.response_format", '"circumplex"')
    return env


@pytest.fixture(autouse=True)
def clean_overrides(site):
    with sqlite3.connect(site["db"]) as c:
        c.execute("DELETE FROM group_settings")
    reset_setting(site, "modules.enabled")
    set_setting(site, "paq.response_format", '"circumplex"')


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


def start_to_first_clip(page, site, code=CODE, lang="en"):
    page.goto(f"{site['url']}/?c={code}&lang={lang}")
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
    page.check("input[name=visit_purpose][value=walk]")
    page.click("#go")

    page.wait_for_selector("#play")
    page.click("#play")
    page.wait_for_function("!document.getElementById('go').disabled", timeout=15000)
    page.click("#go")

    page.wait_for_selector("ol.muted")
    page.click("#go")
    page.wait_for_selector("#paq-circumplex")


def test_full_survey_in_circumplex_mode(site, pw):
    """SVG structure, hover vs click, visible marker, keyboard, language switch, and DB persistence."""
    ctx, page = new_page(pw)
    try:
        start_to_first_clip(page, site)

        # No PAQ item inputs, and all 8 labels + marker live inside svg#paq-circumplex
        assert page.locator("table#paq").count() == 0
        assert page.locator("input[name=pleasant]").count() == 0
        assert page.locator("svg#paq-circumplex text").count() == 8
        assert page.locator("svg#paq-circumplex circle#circumplex-marker").count() == 1
        assert not page.locator("#circumplex-marker").is_visible()
        assert page.locator("#submit").is_disabled()

        # Locked before playback ends: clicking does not place a point
        box = page.locator("#paq-circumplex").bounding_box()
        page.mouse.click(box["x"] + box["width"] * 0.65, box["y"] + box["height"] * 0.35)
        assert not page.locator("#circumplex-marker").is_visible()
        assert page.locator("#submit").is_disabled()

        # Play to unlock
        page.click("#play")
        page.wait_for_selector("#circumplex-wrap:not(.locked)", timeout=15000)
        assert page.locator("#submit").is_disabled()

        # Hovering without clicking must NOT place a marker or enable submit
        page.mouse.move(box["x"] + box["width"] * 0.65, box["y"] + box["height"] * 0.35)
        assert not page.locator("#circumplex-marker").is_visible()
        assert "x:" not in page.locator("#circumplex-readout").inner_text()
        assert page.locator("#submit").is_disabled()

        # Explicit click in upper-right quadrant places visible marker (pleasant > 0, eventful > 0)
        page.mouse.click(box["x"] + box["width"] * 0.65, box["y"] + box["height"] * 0.35)
        assert page.locator("#circumplex-marker").is_visible()
        cx = float(page.locator("#circumplex-marker").get_attribute("cx"))
        cy = float(page.locator("#circumplex-marker").get_attribute("cy"))
        assert cx > 0 and cy < 0
        assert not page.locator("#submit").is_disabled()

        # Language switch updates SVG <text> labels without clearing marker
        page.click("#lang-switch button[data-lang=de]")
        assert "angenehm" in (page.locator("svg#paq-circumplex").text_content() or "")
        assert page.locator("#circumplex-marker").is_visible()
        page.click("#lang-switch button[data-lang=en]")

        heading = page.inner_text("h1")
        page.check("input[name=paq_noticed_sounds][value=birds]")
        page.check("input[name=paq_comfort][value='3']")
        page.click("#submit")
        page.wait_for_function("(h) => { const e = document.querySelector('h1'); return e && e.textContent !== h; }", arg=heading, timeout=15000)

        # Clip 2: keyboard navigation
        page.wait_for_selector("#paq-circumplex")
        assert not page.locator("#circumplex-marker").is_visible()
        page.click("#play")
        page.wait_for_selector("#circumplex-wrap:not(.locked)", timeout=15000)
        page.focus("#paq-circumplex")
        page.keyboard.press("ArrowLeft")
        page.keyboard.press("ArrowDown")
        assert page.locator("#circumplex-marker").is_visible()
        assert not page.locator("#submit").is_disabled()
        page.check("input[name=paq_noticed_sounds][value=birds]")
        page.check("input[name=paq_comfort][value='3']")
        page.click("#submit")

        page.wait_for_function("document.querySelector('h1') && /thank/i.test(document.querySelector('h1').textContent)", timeout=10000)

        rows = db(site, "SELECT response_format, iso_pleasant, iso_eventful, pleasant FROM ratings ORDER BY rating_id DESC LIMIT 2")
        assert len(rows) == 2
        # Clip 1 (older of the two) was upper-right: pleasant > 0, eventful > 0
        assert rows[1][0] == "circumplex" and rows[1][1] > 0 and rows[1][2] > 0 and rows[1][3] is None
        # Clip 2 (newest) was ArrowLeft + ArrowDown from (0, 0): (-0.05, -0.05)
        assert rows[0][0] == "circumplex" and rows[0][1] == pytest.approx(-0.05) and rows[0][2] == pytest.approx(-0.05) and rows[0][3] is None
        assert page.problems == []
    finally:
        ctx.close()


def test_group_config_multi_step_and_next_module_blocked_until_rated(site, pw):
    """Per-group circumplex + extra clip step + follow-up RGT module: cannot advance without valid saved ratings."""
    set_setting(site, "paq.response_format", '"items"')
    set_setting(site, "modules.enabled", '["paq", "comment", "rgt"]')
    with sqlite3.connect(site["db"]) as c:
        c.execute("INSERT INTO group_settings (skey, svalue, updated_at, gcode) VALUES ('paq.response_format', '\"circumplex\"', 'x', 'CIRCGRPCODE')")

    ctx, page = new_page(pw)
    try:
        start_to_first_clip(page, site, code=GROUP_CODE)
        for clip_idx in range(N_CLIPS):
            page.wait_for_selector("#paq-circumplex")
            assert page.locator("table#paq").count() == 0
            assert page.locator("#step-comment").is_hidden()
            assert page.locator("#submit").is_disabled()

            page.click("#play")
            page.wait_for_selector("#circumplex-wrap:not(.locked)", timeout=15000)
            assert page.locator("#submit").is_disabled()

            box = page.locator("#paq-circumplex").bounding_box()
            page.mouse.click(box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.5)
            assert not page.locator("#submit").is_disabled()
            page.check("input[name=paq_noticed_sounds][value=birds]")
            page.check("input[name=paq_comfort][value='3']")
            page.click("#submit")

            # Comment step only appears after circumplex point is submitted
            page.wait_for_selector("#step-comment:not([hidden])")
            page.click("#comment-next")

        # Only after all clips are saved does the next module (Part 2) appear
        page.wait_for_selector(".panel.part", timeout=10000)
        assert db(site, "SELECT COUNT(*) FROM ratings WHERE response_format = 'circumplex'")[0][0] >= N_CLIPS
        assert page.problems == []
    finally:
        ctx.close()
