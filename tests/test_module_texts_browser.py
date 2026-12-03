"""Browser integration test: file-based module texts and DB override precedence in Playwright."""
from __future__ import annotations

import json
import sqlite3

import pytest

sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def pw():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as e:
            pytest.skip(f"Chromium not available: {e}")
        yield p, b
        b.close()


def new_page(pw):
    _, b = pw
    ctx = b.new_context(viewport={"width": 1280, "height": 800})
    page = ctx.new_page()
    page.problems = []
    page.on("pageerror", lambda e: page.problems.append(f"page error: {e}"))
    page.on("console", lambda m: m.type == "error" and "favicon" not in m.text and page.problems.append(f"console: {m.text}"))
    return ctx, page


def test_browser_uses_module_texts_and_db_overrides(env, pw):
    """Browser displays module text file values, overridden by text_overrides and group_texts."""
    with sqlite3.connect(env["db"]) as c:
        c.execute("DELETE FROM text_overrides")
        c.execute("DELETE FROM group_texts")
        c.execute("DELETE FROM settings WHERE skey = 'device.block_mobile'")
        c.execute("INSERT INTO settings (skey, svalue, updated_at) VALUES ('device.block_mobile', 'false', 'x')")

    core_en = env["priv"] / "modules" / "core" / "texts" / "en.json"
    orig = core_en.read_text(encoding="utf-8")
    try:
        data = json.loads(orig)
        data["welcome_title"] = "Pilot File Title"
        core_en.write_text(json.dumps(data), encoding="utf-8")

        ctx, page = new_page(pw)
        try:
            # 1. Module text file overrides static/texts.json
            page.goto(f"{env['url']}/?c=OPENCODE&lang=en")
            page.wait_for_selector("h1")
            assert page.locator("h1").inner_text().strip() == "Pilot File Title"

            # 2. Study-wide DB override beats module text file
            with sqlite3.connect(env["db"]) as c:
                c.execute("INSERT INTO text_overrides (lang, tkey, tvalue) VALUES ('en', 'welcome_title', 'DB Override Title')")
            page.reload()
            page.wait_for_selector("h1")
            assert page.locator("h1").inner_text().strip() == "DB Override Title"

            # 3. Group DB override beats study-wide DB override
            with sqlite3.connect(env["db"]) as c:
                c.execute("INSERT INTO group_texts (lang, tkey, tvalue, gcode) VALUES ('en', 'welcome_title', 'Group Override Title', 'TSTGCODE')")
            page.goto(f"{env['url']}/?c=TSTGCODE&lang=en")
            page.wait_for_selector("h1")
            assert page.locator("h1").inner_text().strip() == "Group Override Title"
            assert page.problems == []
        finally:
            ctx.close()
    finally:
        core_en.write_text(orig, encoding="utf-8")
