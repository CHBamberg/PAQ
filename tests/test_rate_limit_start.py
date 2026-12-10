"""Rate limits are checked before intake and test sessions do not consume the limit."""
from playwright.sync_api import sync_playwright

from test_api import call, start, TESTGRP, LIMITED


def test_rate_limit_before_intake_and_test_exemption(env):
    config = env["priv"] / "config.local.ini"
    config.write_text(config.read_text() + "access.max_sessions_per_ip_hour = 1\n")
    # First exhaust the production group's limit from this network.
    assert start(env, code=LIMITED)[0] == 200
    assert start(env, code=LIMITED)[0] == 200
    assert call(env, "start_check", c=LIMITED)[0] == 429
    assert start(env, code=LIMITED)[0] == 429
    # The test group must be able to start repeatedly even when the IP is limited.
    assert call(env, "start_check", c=TESTGRP)[0] == 200
    test_pid = start(env, code=TESTGRP)[1]["participant_id"]
    assert start(env, code=TESTGRP)[0] == 200
    status, data = call(env, "session", "POST", {"language": "en", "access_code": LIMITED}, c=TESTGRP)
    assert status == 400 and data["detail"] == "access_code_mismatch"
    status, _ = call(env, "session", "POST", {"language": "en", "access_code": LIMITED,
                                                "participant_id": test_pid}, pid=test_pid)
    assert status == 429
    import sqlite3
    with sqlite3.connect(env["db"]) as db:
        assert db.execute("SELECT COUNT(*) FROM session_starts").fetchone()[0] == 2
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(f"{env['url']}/?c={LIMITED}&lang=en")
        page.wait_for_selector("#consent")
        page.check("#consent")
        page.click("#go")
        page.wait_for_function("document.body.innerText.includes('Several sessions')")
        assert page.locator("input[name=age_group]").count() == 0
        page = browser.new_page()
        page.goto(f"{env['url']}/?c={TESTGRP}&lang=en")
        page.wait_for_selector("#consent")
        page.check("#consent")
        page.click("#go")
        page.wait_for_selector("input[name=age_group]")
        browser.close()
