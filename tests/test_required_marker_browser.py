"""Browser test: required-field asterisk (*) markers and legend on survey form pages.

    pip install pytest playwright && playwright install chromium
    pytest tests/test_required_marker_browser.py
"""
from __future__ import annotations

import math
import sqlite3
import struct
import wave

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

CODE = "REQMRK-CODE"


def write_wav(path, seconds=2.0, freq=440.0, rate=8000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(3000 * math.sin(2 * math.pi * freq * i / rate))) for i in range(int(seconds * rate))))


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
        write_wav(audio / "req_01.wav", freq=330)
        c.execute("INSERT INTO clips (clip_id, filename) VALUES (1, 'req_01.wav')")
        c.execute("INSERT INTO clip_use (clip_id, module_id) VALUES (1, 'paq')")
    with open(env["priv"] / "access_codes.csv", "a", encoding="utf-8") as f:
        f.write("REQMRKCODE,0,,required marker browser\n")
    set_setting(env, "device.block_mobile", "false")
    set_setting(env, "attention.enabled", "false")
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


@pytest.fixture(autouse=True)
def clean_settings(site):
    reset_setting(site, "interface.annex_a2_required")
    reset_setting(site, "interface.participant_id")


def label_has_req(page, text_key_selector):
    """Check whether the label.block immediately preceding a field has a .req asterisk."""
    return page.locator(text_key_selector).count() > 0


def test_consent_has_no_markers(site, pw):
    """The consent page does not show required-field asterisks or the legend."""
    ctx, page = new_page(pw)
    try:
        page.goto(f"{site['url']}/?c={CODE}&lang=en")
        page.wait_for_selector("#consent")
        assert page.locator(".req").count() == 0
        assert page.locator(".req-legend").count() == 0
        assert page.problems == []
    finally:
        ctx.close()


def test_demographics_markers_default_required(site, pw):
    """By default: all 5 standard demographics + 2 Annex A.2 questions show *; legend visible."""
    ctx, page = new_page(pw)
    try:
        page.goto(f"{site['url']}/?c={CODE}&lang=en")
        page.wait_for_selector("#consent")
        page.check("#consent"); page.click("#go")
        page.wait_for_selector("input[name=age_group]")

        assert page.locator(".req-legend").inner_text().strip() == "* required"
        reqs = page.locator("label.block .req")
        assert reqs.count() == 7
        for i in range(7):
            assert reqs.nth(i).inner_text().strip() == "*"
            assert reqs.nth(i).get_attribute("aria-hidden") == "true"

        for field in ("age_group", "gender", "first_language", "sound_expertise", "residence", "site_relation", "participant_type"):
            label = page.locator(f"label.block:has(+ div.radios input[name={field}])")
            assert label.locator(".req").count() == 1
        assert page.problems == []
    finally:
        ctx.close()


def test_demographics_markers_when_annex_a2_optional(site, pw):
    """When interface.annex_a2_required is false, only the 5 standard questions show *; Annex A.2 do not."""
    set_setting(site, "interface.annex_a2_required", "false")
    ctx, page = new_page(pw)
    try:
        page.goto(f"{site['url']}/?c={CODE}&lang=en")
        page.wait_for_selector("#consent")
        page.check("#consent"); page.click("#go")
        page.wait_for_selector("input[name=age_group]")

        assert page.locator("label.block .req").count() == 5
        for field in ("age_group", "gender", "first_language", "sound_expertise", "residence"):
            label = page.locator(f"label.block:has(+ div.radios input[name={field}])")
            assert label.locator(".req").count() == 1
        for field in ("site_relation", "participant_type"):
            label = page.locator(f"label.block:has(+ div.radios input[name={field}])")
            assert label.locator(".req").count() == 0
        assert page.problems == []
    finally:
        ctx.close()


def test_listening_situation_markers(site, pw):
    """On the listening-situation page, only device and environment have *; headphone model and hearing do not."""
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

        assert page.locator(".req-legend").inner_text().strip() == "* required"
        assert page.locator("label.block .req").count() == 3
        assert page.locator("label.block:has(+ div.radios input[name=device]) .req").count() == 1
        assert page.locator("label.block:has(+ div.radios input[name=env]) .req").count() == 1
        assert page.locator("label.block:has(+ div.radios input[name=visit_purpose]) .req").count() == 1
        assert page.locator("label.block[for=hp] .req").count() == 0
        assert page.locator("label.block:has(+ div.radios input[name=hear]) .req").count() == 0
        assert page.problems == []
    finally:
        ctx.close()


@pytest.mark.parametrize("lang, expected_legend", [("en", "* required"), ("de", "* Pflichtangabe")])
def test_legend_translated_and_follows_language_switch(site, pw, lang, expected_legend):
    """The legend is shown in en/de and updates when switching language."""
    ctx, page = new_page(pw)
    try:
        page.goto(f"{site['url']}/?c={CODE}&lang={lang}")
        page.wait_for_selector("#consent")
        page.check("#consent"); page.click("#go")
        page.wait_for_selector("input[name=age_group]")
        assert page.locator(".req-legend").inner_text().strip() == expected_legend

        other_lang, other_legend = ("de", "* Pflichtangabe") if lang == "en" else ("en", "* required")
        page.click(f"#lang-switch button[data-lang={other_lang}]")
        assert page.locator(".req-legend").inner_text().strip() == other_legend
        assert page.problems == []
    finally:
        ctx.close()


def test_identifier_page_marker(site, pw):
    """When interface.participant_id is 'ask', the identifier input has * and the legend."""
    set_setting(site, "interface.participant_id", '"ask"')
    ctx, page = new_page(pw)
    try:
        page.goto(f"{site['url']}/?c={CODE}&lang=en")
        page.wait_for_selector("#consent")
        page.check("#consent"); page.click("#go")
        page.wait_for_selector("#ext_id")

        assert page.locator(".req-legend").inner_text().strip() == "* required"
        assert page.locator("label.block[for=ext_id] .req").count() == 1
        assert page.problems == []
    finally:
        ctx.close()
