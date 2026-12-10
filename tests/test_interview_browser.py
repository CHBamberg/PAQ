"""Browser test: the interview step on the clip page, before or after the rating; the player stays on the page."""
from __future__ import annotations

import sqlite3

import pytest

from test_browser import KEYS, db, new_page, pw, set_setting, write_wav  # noqa: F401  (pw is a fixture)

CODE = "TSTGCODE"          # test group: listening is not enforced


@pytest.fixture(scope="module")
def site(env):
    audio = env["base"] / "public" / "audio"
    audio.mkdir(exist_ok=True)
    with sqlite3.connect(env["db"]) as c:
        c.execute("DELETE FROM clip_use"); c.execute("DELETE FROM clips")
        for i in range(1, 4):
            name = f"iv_{i:02d}.wav"
            write_wav(audio / name, freq=220 * i)
            c.execute("INSERT INTO clips (clip_id, filename) VALUES (?,?)", (i, name))
            c.execute("INSERT INTO clip_use (clip_id, module_id) VALUES (?, 'paq')", (i,))
    set_setting(env, "stimuli.clips_per_participant", "2")
    set_setting(env, "attention.enabled", "false")
    set_setting(env, "device.block_mobile", "false")
    return env


def to_first_clip(page, site):
    page.goto(f"{site['url']}/?c={CODE}&lang=en")
    page.wait_for_selector("#consent")
    page.check("#consent"); page.click("#go")
    page.wait_for_selector("input[name=age_group]")
    for name, val in [("age_group", "25-34"), ("gender", "na"), ("first_language", "en"), ("sound_expertise", "hobby"), ("residence", "city")]:
        page.check(f"input[name={name}][value='{val}']")
    page.check("input[name=site_relation][value=resident]")
    page.check("input[name=participant_type][value=lay]")
    page.click("#go")
    page.wait_for_selector("input[name=device]")
    page.check("input[name=device][value=headphones]"); page.check("input[name=env][value=quiet]"); page.check("input[name=hear][value=no]"); page.check("input[name=visit_purpose][value=walk]")
    page.click("#go")
    page.wait_for_selector("#play")
    page.click("#play")
    page.wait_for_function("!document.getElementById('go').disabled", timeout=15000)
    page.click("#go")
    page.wait_for_selector("ol.muted")
    page.click("#go")
    page.wait_for_selector("#paq", state="attached", timeout=15000)


def rate(page):
    for k in KEYS:
        page.check(f"input[name={k}][value='3']")
    page.check("input[name=paq_noticed_sounds][value=birds]")
    page.check("input[name=paq_comfort][value='3']")


def test_interview_before_rating(site, pw):
    set_setting(site, "modules.enabled", '["interview","paq"]')
    ctx, page = new_page(pw, "desktop")
    try:
        to_first_clip(page, site)
        assert page.is_visible("#step-interview") and not page.is_visible("#step-paq")
        assert page.is_visible(".player")                          # the clip stays on the page
        assert "interview with the researcher" in page.inner_text("#step-interview")
        page.click("#interview-done")
        page.wait_for_selector("#step-paq", state="visible")
        assert not page.is_visible("#step-interview") and page.is_visible(".player")
        rate(page)
        heading = page.inner_text("h1")
        page.click("#submit")
        page.wait_for_selector("#step-interview", state="visible", timeout=15000)   # next clip: interview again
        assert db(site, "SELECT COUNT(*) FROM interview_steps WHERE event='done'")[0][0] >= 1
        assert db(site, "SELECT COUNT(*) FROM ratings")[0][0] >= 1
    finally:
        ctx.close()


def test_interview_after_rating(site, pw):
    set_setting(site, "modules.enabled", '["paq","interview"]')
    ctx, page = new_page(pw, "desktop")
    try:
        to_first_clip(page, site)
        assert page.is_visible("#step-paq") and not page.is_visible("#step-interview")
        rate(page)
        page.click("#submit")
        page.wait_for_selector("#step-interview", state="visible", timeout=15000)
        assert not page.is_visible("#step-paq") and page.is_visible(".player")
        n = db(site, "SELECT COUNT(*) FROM ratings")[0][0]                              # sent only after the last step
        page.click("#interview-done")
        page.wait_for_selector("#step-paq", state="visible", timeout=15000)            # next clip, rating first
        assert db(site, "SELECT COUNT(*) FROM ratings")[0][0] == n + 1
    finally:
        ctx.close()


def test_admin_modules_reorder_by_drag(site, pw):
    """The cards of the Modules page can be dragged; the position numbers follow and are saved."""
    set_setting(site, "modules.enabled", '["paq","interview"]')
    ctx, page = new_page(pw, "desktop")
    try:
        page.goto(f"{site['url']}/admin.php")
        page.fill("input[name=password]", "secret-pw")
        page.click("button")
        page.wait_for_selector("nav")
        page.goto(f"{site['url']}/admin.php?tab=modules")
        page.wait_for_selector(".modcard")
        pos = lambda mid: page.input_value(f"input[name='order[{mid}]']")
        assert (pos("paq"), pos("interview")) == ("1", "2")
        page.drag_and_drop(".modcard:has(input[value=interview])", ".modcard:has(input[value=paq])")
        assert (pos("paq"), pos("interview")) == ("2", "1")
        page.click(".modcard:has(input[value=interview]) .mvdn")        # arrow buttons as fallback
        assert (pos("paq"), pos("interview")) == ("1", "2")
        page.click(".modcard:has(input[value=paq]) .mvdn")
        page.click("button:has-text('Save modules')")
        page.wait_for_selector("text=Modules saved: interview, paq")
        assert db(site, "SELECT svalue FROM settings WHERE skey='modules.enabled'")[0][0] == '["interview","paq"]'
    finally:
        ctx.close()


def test_report_plot_shows_eight_attributes_and_iso(site, pw):
    """Report > Results: spokes for the eight attributes, a polygon and an ISO diamond per recording, two ISO axes."""
    assert db(site, "SELECT COUNT(*) FROM ratings")[0][0] >= 1          # ratings from the tests above; the report counts finished sessions
    with sqlite3.connect(site["db"]) as c:
        c.execute("UPDATE participants SET finished_at='2026-01-01T10:10:00Z', stop_reason='completed'")
    ctx, page = new_page(pw, "desktop")
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        page.goto(f"{site['url']}/report.php?include_test=1")
        page.fill("input[name=password]", "secret-pw")
        page.click("button")
        page.goto(f"{site['url']}/report.php?include_test=1")
        page.wait_for_selector("#plot polygon", state="attached", timeout=15000)
        labels = page.eval_on_selector_all("#plot text", "els => els.map(e => e.textContent)")
        for k in KEYS:
            assert k in labels
        assert "ISOPleasant" in page.inner_text("#s3 ~ p.small") and "ISOEventful" in page.inner_text("#s3 ~ p.small")
        assert page.locator("#plot path").count() >= 1                    # ISO diamonds
        n = page.locator("#plot polygon").count()
        page.locator("#plot-legend input").first.uncheck()
        assert page.locator("#plot polygon").count() == n - 1
        assert not errors
    finally:
        ctx.close()


def test_scales_and_interview_in_the_saved_order(site, pw):
    """paq, PRSS-SF, ROS, interview on one clip page: each step in turn, everything saved with the last one."""
    set_setting(site, "modules.enabled", '["paq","prss","ros","interview"]')
    ctx, page = new_page(pw, "desktop")
    try:
        to_first_clip(page, site)
        before = db(site, "SELECT COUNT(*) FROM ratings")[0][0]
        page.click("#submit")                                               # nothing answered yet
        assert page.is_visible("#msg") and page.inner_text("#msg") == "Please answer all eight rows."
        rate(page); page.click("#submit")
        page.wait_for_selector("#step-prss", state="visible")
        assert not page.is_visible("#step-paq") and page.is_visible(".player")
        text = page.inner_text("#step-prss")
        assert "fascinating qualities" in text and "Fascination" not in text and "Being-Away" not in text   # subscale names are not shown
        page.click("#go-prss")                                              # incomplete: stays
        assert page.is_visible("#msg-prss")
        assert page.inner_text("#msg-prss") == "Please answer every row."        # plain text, no markup
        for k in range(1, 6):
            page.check(f"input[name=prss_prss{k}][value='5']")
        page.click("#go-prss")
        page.wait_for_selector("#step-ros", state="visible")
        assert "I feel relaxed." in page.inner_text("#step-ros") and "Relaxation" not in page.inner_text("#step-ros")
        for k in range(1, 7):
            page.check(f"input[name=ros_ros{k}][value='6']")
        page.click("#go-ros")
        page.wait_for_selector("#step-interview", state="visible")
        assert db(site, "SELECT COUNT(*) FROM ratings")[0][0] == before      # nothing saved before the last step
        page.click("#interview-done")
        page.wait_for_selector("#step-paq", state="visible", timeout=15000)   # next clip
        assert db(site, "SELECT COUNT(*) FROM ratings")[0][0] == before + 1
        assert db(site, "SELECT COUNT(*) FROM scale_answers WHERE value IN (5, 6)")[0][0] >= 11
    finally:
        ctx.close()


def test_volume_test_keeps_playing_when_the_window_loses_focus(site, pw):
    """Pausing on blur/hidden applies to the clips, not to the volume setting (where it only gets in the way)."""
    set_setting(site, "interface.pause_on_blur", "true")
    set_setting(site, "interface.pause_when_hidden", "true")
    ctx, page = new_page(pw, "desktop")
    try:
        page.goto(f"{site['url']}/?c={CODE}&lang=en")
        page.wait_for_selector("#consent"); page.check("#consent"); page.click("#go")
        page.wait_for_selector("input[name=age_group]")
        for name, val in [("age_group", "25-34"), ("gender", "na"), ("first_language", "en"), ("sound_expertise", "hobby"), ("residence", "city")]:
            page.check(f"input[name={name}][value='{val}']")
        page.check("input[name=site_relation][value=resident]")
        page.check("input[name=participant_type][value=lay]")
        page.click("#go")
        page.wait_for_selector("input[name=device]")
        page.check("input[name=device][value=headphones]"); page.check("input[name=env][value=quiet]"); page.check("input[name=hear][value=no]"); page.check("input[name=visit_purpose][value=walk]")
        page.click("#go")
        page.wait_for_selector("#play"); page.click("#play")
        page.wait_for_function("!document.getElementById('go').disabled", timeout=15000)
        page.evaluate("window.dispatchEvent(new Event('blur')); Object.defineProperty(document, 'hidden', {value: true, configurable: true}); document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_timeout(300)
        assert page.evaluate("import('/static/app.js').then(m => m.active.size)") == 0       # the volume sound is not paused by the rule
        assert page.get_attribute("#play", "data-i18n") == "pause"                            # still playing
        assert not page.is_visible("#leftnote")
    finally:
        ctx.close()
