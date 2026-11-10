"""Browser test: the identifier page ("ask"), the identifier from the link ("url"), and the default (nothing asked)."""
from __future__ import annotations

import sqlite3

import pytest

from test_browser import db, new_page, pw, set_setting, write_wav  # noqa: F401  (pw is a fixture)

CODE = "TSTGCODE"          # test group


@pytest.fixture(scope="module")
def site(env):
    audio = env["base"] / "public" / "audio"
    audio.mkdir(exist_ok=True)
    with sqlite3.connect(env["db"]) as c:
        c.execute("DELETE FROM clip_use"); c.execute("DELETE FROM clips")
        for i in range(1, 4):
            name = f"pid_{i:02d}.wav"
            write_wav(audio / name, freq=220 * i)
            c.execute("INSERT INTO clips (clip_id, filename) VALUES (?,?)", (i, name))
            c.execute("INSERT INTO clip_use (clip_id, module_id) VALUES (?, 'paq')", (i,))
    set_setting(env, "modules.enabled", '["paq"]')
    set_setting(env, "device.block_mobile", "false")
    set_setting(env, "interface.demographics", "false")
    set_setting(env, "interface.listening_situation", "false")
    yield env
    set_setting(env, "interface.participant_id", None)
    set_setting(env, "interface.participant_id_param", None)


def consent(page, url):
    page.goto(url)
    page.wait_for_selector("#consent")
    page.check("#consent")


def test_nothing_is_asked_by_default(site, pw):
    set_setting(site, "interface.participant_id", None)
    ctx, page = new_page(pw, "desktop")
    try:
        consent(page, f"{site['url']}/?c={CODE}&lang=en&pid=SNEAKY")
        assert "Your identifier" not in page.inner_text("#app")
        page.click("#go")
        page.wait_for_selector("#play")                         # straight to the volume page
        assert db(site, "SELECT external_id FROM participants ORDER BY started_at DESC LIMIT 1")[0][0] is None
        assert not page.problems, page.problems
    finally:
        ctx.close()


def test_ask_mode_has_an_identifier_page(site, pw):
    set_setting(site, "interface.participant_id", '"ask"')
    ctx, page = new_page(pw, "desktop")
    try:
        consent(page, f"{site['url']}/?c={CODE}&lang=en")
        page.click("#go")
        page.wait_for_selector("#ext_id")
        page.fill("#ext_id", "bad id!")
        page.click("#go")
        assert page.is_visible("#msg")
        assert page.query_selector("#play") is None
        page.fill("#ext_id", "ABC-123")
        page.click("#go")
        page.wait_for_selector("#play")
        assert db(site, "SELECT external_id FROM participants ORDER BY started_at DESC LIMIT 1")[0][0] == "ABC-123"
        assert not [p for p in page.problems if "HTTP 400" not in p], page.problems
    finally:
        ctx.close()


def test_url_mode_takes_it_from_the_link_and_shows_it(site, pw):
    set_setting(site, "interface.participant_id", '"url"')
    set_setting(site, "interface.participant_id_param", '"PROLIFIC_PID"')
    ctx, page = new_page(pw, "desktop")
    try:
        consent(page, f"{site['url']}/?c={CODE}&lang=en&PROLIFIC_PID=5f3a9c")
        assert "5f3a9c" in page.inner_text("#app")             # shown before the participant agrees
        page.click("#go")
        page.wait_for_selector("#play")                         # no identifier page
        assert db(site, "SELECT external_id FROM participants ORDER BY started_at DESC LIMIT 1")[0][0] == "5f3a9c"
        assert not page.problems, page.problems
    finally:
        ctx.close()


def test_url_mode_asks_when_the_link_has_no_valid_value(site, pw):
    set_setting(site, "interface.participant_id", '"url"')
    set_setting(site, "interface.participant_id_param", '"PROLIFIC_PID"')
    ctx, page = new_page(pw, "desktop")
    try:
        consent(page, f"{site['url']}/?c={CODE}&lang=en&PROLIFIC_PID=%3Cscript%3E")
        assert "script" not in page.inner_text("#app").lower()
        page.click("#go")
        page.wait_for_selector("#ext_id")
    finally:
        ctx.close()
