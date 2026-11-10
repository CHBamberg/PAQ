"""Browser test: the identifier page ("ask"), the identifier from the link ("url"), and the default (nothing asked)."""
from __future__ import annotations

import sqlite3

import pytest

from test_admin import PASSWORD
from test_browser import db, new_page, pw, run_survey, set_setting, write_wav  # noqa: F401  (pw is a fixture)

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


# ------------------------------------------------------------------ whole questionnaire, then look at the results

@pytest.mark.parametrize("mode,link_extra,typed", [("url", "&pid=01", None), ("ask", "", "TYPED-7")])
def test_whole_questionnaire_with_an_identifier_and_the_report(site, pw, mode, link_extra, typed):
    """Fill in every page like a participant, then check: database, report page (as the admin sees it) and CSV downloads."""
    expected = "01" if mode == "url" else typed
    with sqlite3.connect(site["db"]) as c:                           # enough recordings for the attention check
        for i in range(4, 6):
            name = f"pid_{i:02d}.wav"
            write_wav(site["base"] / "public" / "audio" / name, freq=220 * i)
            c.execute("INSERT OR IGNORE INTO clips (clip_id, filename) VALUES (?,?)", (i, name))
            c.execute("INSERT OR IGNORE INTO clip_use (clip_id, module_id) VALUES (?, 'paq')", (i,))
    set_setting(site, "interface.demographics", "true")
    set_setting(site, "interface.listening_situation", "true")
    set_setting(site, "interface.participant_id", f'"{mode}"')
    set_setting(site, "interface.participant_id_param", '"pid"')
    ctx, page = new_page(pw, "desktop")
    try:
        run_survey(page, f"{site['url']}/?c={CODE}&lang=en{link_extra}", ext_id=typed)
        assert not [p for p in page.problems if "HTTP 400" not in p], page.problems

        row = db(site, "SELECT participant_id, external_id, finished_at FROM participants ORDER BY started_at DESC LIMIT 1")[0]
        assert row[1] == expected and row[2] is not None, row

        # the report page, rendered in the browser after the admin has logged in
        page.goto(f"{site['url']}/admin.php")
        page.fill("input[name=password]", PASSWORD)
        page.press("input[name=password]", "Enter")
        page.goto(f"{site['url']}/report.php?include_test=1&include_unfinished=1")
        page.wait_for_selector("#t-people tr", state="attached")
        page.click("summary:has-text('All sessions')")                  # the table is inside a closed block
        page.wait_for_selector("#t-people tr", state="visible")
        headers = page.eval_on_selector_all("#t-people th", "els => els.map(e => e.textContent.trim())")
        assert "ID" in headers, headers
        cells = page.eval_on_selector_all("#t-people tr", "rows => rows.map(r => [...r.children].map(c => c.textContent.trim()))")
        assert any(len(r) > 1 and r[0] == row[0] and r[headers.index("ID")] == expected for r in cells), cells

        # the CSV downloads
        for what in ("participants", "ratings"):
            text = page.request.get(f"{site['url']}/report.php?download={what}&include_test=1&include_unfinished=1").text().lstrip("\ufeff")
            lines = text.splitlines()
            col = lines[0].split(",").index("external_id")
            mine = [l.split(",") for l in lines[1:] if l.startswith(row[0])]
            assert mine and all(m[col] == expected for m in mine), (what, mine[:2])
    finally:
        ctx.close()
